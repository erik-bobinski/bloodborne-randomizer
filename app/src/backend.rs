//! Talks to BloodborneRandomizer.exe, which does all of the actual work.
use std::{
    io::{BufRead, BufReader, Write},
    os::windows::process::CommandExt,
    path::{Path, PathBuf},
    process::{Child, ChildStdin, Command, Stdio},
};

use anyhow::{Context as _, Result, bail};
use serde::{Deserialize, de::DeserializeOwned};

const CREATE_NO_WINDOW: u32 = 0x0800_0000;
const PROTOCOL: u32 = 2;

/// Which model to draw, and which of its parts to show.
#[derive(Clone, Debug, PartialEq, Eq, Hash, Deserialize)]
pub struct Look {
    pub model: String,
    pub parts: u32,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Enemy {
    pub id: String,
    pub name: String,
    pub picture: Look,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Boss {
    pub id: String,
    pub name: String,
    /// `main`, `dlc` or `chalice`.
    pub group: String,
    pub picture: Look,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Catalog {
    protocol: u32,
    pub version: String,
    pub enemies: Vec<Enemy>,
    pub bosses: Vec<Boss>,
    pub boss_presets: std::collections::HashMap<String, Vec<String>>,
}

impl Catalog {
    /// The main game's and The Old Hunters' bosses, which are in until the player changes them.
    pub fn usual_bosses(&self) -> &[String] {
        self.boss_presets.get("main").map_or(&[], Vec::as_slice)
    }

    /// Every picture the pages show.
    pub fn looks(&self) -> std::collections::HashSet<&Look> {
        self.enemies.iter().map(|enemy| &enemy.picture).chain(self.bosses.iter().map(|boss| &boss.picture)).collect()
    }
}

#[derive(Clone, Debug, Default, Deserialize)]
pub struct FolderCheck {
    pub ok: bool,
    #[serde(default)]
    pub path: PathBuf,
    #[serde(default)]
    pub message: String,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Checks {
    pub game: FolderCheck,
    pub mods: FolderCheck,
}

/// A seed already made for BBPort.
#[derive(Clone, Debug, Deserialize)]
pub struct Seed {
    pub name: String,
    pub seed: String,
    pub active: bool,
    pub off_in_bbport: bool,
    /// Seconds since 1970.
    pub made: u64,
}

#[derive(Clone, Debug, Deserialize)]
pub struct Library {
    pub seeds: Vec<Seed>,
    /// Other mods that change the same files as the active seed.
    pub conflicts: Vec<String>,
}

#[derive(Clone, Debug)]
pub enum SeedAction {
    List,
    Use(String),
    UseOriginal,
    Remove(String),
}

#[derive(Clone, Debug, Deserialize)]
#[serde(tag = "event", rename_all = "lowercase")]
pub enum Event {
    Log { line: String },
    Done { path: PathBuf, spoilers: Option<PathBuf>, warning: Option<String> },
    Failed { message: String, log: Option<PathBuf> },
    Cancelled { message: String },
}

#[derive(Clone)]
pub struct Backend {
    program: PathBuf,
    leading: Vec<String>,
    folder: PathBuf,
}

impl Backend {
    /// The randomizer beside this app, or `BB_RANDOMIZER_BACKEND` (program;argument;...) for development.
    pub fn locate() -> Result<Self> {
        if let Ok(value) = std::env::var("BB_RANDOMIZER_BACKEND") {
            let mut parts = value.split(';').map(str::to_owned);
            let program = PathBuf::from(parts.next().unwrap_or_default());
            return Ok(Self { program, leading: parts.collect(), folder: std::env::current_dir()? });
        }
        let folder = std::env::current_exe()?.parent().context("no program folder")?.to_owned();
        for place in [folder.clone(), folder.join("randomizer")] {
            let program = place.join("BloodborneRandomizer.exe");
            if program.is_file() {
                return Ok(Self { program, leading: Vec::new(), folder: place });
            }
        }
        bail!("Keep this app in the same folder as BloodborneRandomizer.exe, then open it again.")
    }

    fn command(&self) -> Command {
        let mut command = Command::new(&self.program);
        command.args(&self.leading).current_dir(&self.folder).creation_flags(CREATE_NO_WINDOW);
        command
    }

    fn ask<T: DeserializeOwned>(&self, arguments: &[&str]) -> Result<T> {
        let output = self
            .command()
            .args(arguments)
            .stdin(Stdio::null())
            .output()
            .context("The randomizer couldn't be started")?;
        if !output.status.success() {
            let errors = String::from_utf8_lossy(&output.stderr);
            let reason = errors.lines().last().unwrap_or("The randomizer stopped unexpectedly");
            bail!("{}", reason.trim_start_matches("Error: "));
        }
        serde_json::from_slice(&output.stdout).context("The randomizer gave an unexpected answer")
    }

    pub fn describe(&self) -> Result<Catalog> {
        let catalog: Catalog = self.ask(&["describe"])?;
        if catalog.protocol != PROTOCOL {
            bail!("This app and BloodborneRandomizer.exe are from different versions.");
        }
        Ok(catalog)
    }

    pub fn check(&self, request: Vec<u8>) -> Result<Checks> {
        let file = RequestFile::new(&request)?;
        self.ask(&["check", &file.0.to_string_lossy()])
    }

    pub fn seeds(&self, request: Vec<u8>, action: &SeedAction) -> Result<Library> {
        let file = RequestFile::new(&request)?;
        let path = file.0.to_string_lossy();
        match action {
            SeedAction::List => self.ask(&["seeds", &path]),
            SeedAction::Use(name) => self.ask(&["use", &path, name]),
            SeedAction::UseOriginal => self.ask(&["use", &path, "-"]),
            SeedAction::Remove(name) => self.ask(&["remove", &path, name]),
        }
    }

    pub fn run(&self, request: Vec<u8>) -> Result<(Run, async_channel::Receiver<Event>)> {
        let file = RequestFile::new(&request)?;
        let mut child = self
            .command()
            .arg("run")
            .arg(&file.0)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .context("The randomizer couldn't be started")?;
        let input = child.stdin.take();
        let output = child.stdout.take().context("no output")?;
        let errors = child.stderr.take().context("no error output")?;
        let (sender, receiver) = async_channel::unbounded();
        let notes = sender.clone();
        std::thread::spawn(move || {
            for line in BufReader::new(errors).lines().map_while(Result::ok) {
                let _ = notes.send_blocking(Event::Log { line });
            }
        });
        std::thread::spawn(move || {
            let mut finished = false;
            for line in BufReader::new(output).lines().map_while(Result::ok) {
                if let Ok(event) = serde_json::from_str::<Event>(&line) {
                    finished |= !matches!(event, Event::Log { .. });
                    let _ = sender.send_blocking(event);
                }
            }
            let _ = child.wait();
            drop(file);
            if !finished {
                let message = "The randomizer stopped unexpectedly. The log has its last messages.";
                let _ = sender.send_blocking(Event::Failed { message: message.into(), log: None });
            }
        });
        Ok((Run { input }, receiver))
    }
}

/// A run in progress. Dropping it closes the randomizer's input, which also stops it.
pub struct Run {
    input: Option<ChildStdin>,
}

impl Run {
    pub fn cancel(&mut self) {
        if let Some(mut input) = self.input.take() {
            let _ = input.write_all(b"cancel\n");
        }
    }
}

struct RequestFile(PathBuf);

impl RequestFile {
    fn new(request: &[u8]) -> Result<Self> {
        use std::sync::atomic::{AtomicU64, Ordering};
        static NEXT: AtomicU64 = AtomicU64::new(0);
        let name = format!(
            "bb-randomizer-{}-{}.json",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        );
        let path = std::env::temp_dir().join(name);
        std::fs::write(&path, request)?;
        Ok(Self(path))
    }
}

impl Drop for RequestFile {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}

/// Show a folder, or select a file inside its folder.
pub fn reveal(path: &Path) {
    let mut command = Command::new("explorer.exe");
    if path.is_file() {
        command.raw_arg(format!("/select,\"{}\"", path.display()));
    } else {
        command.arg(path);
    }
    let _: std::io::Result<Child> = command.spawn();
}

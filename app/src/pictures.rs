//! Keeps the enemy pictures: drawn once from the player's game, then reused.
use std::{
    path::{Path, PathBuf},
    sync::{Arc, Mutex},
};

use crate::{backend::Look, model::data_folder, portrait};

/// Change the number when the drawing changes, so old pictures are drawn again.
const FOLDER: &str = "pictures-1";

pub fn file(look: &Look) -> PathBuf {
    data_folder().join(FOLDER).join(format!("{}-{}.png", look.model, look.parts))
}

/// Draw `missing` on a few background threads. Each finished picture is announced once.
pub fn draw(characters: &Path, missing: Vec<Look>) -> async_channel::Receiver<PathBuf> {
    let (sender, receiver) = async_channel::unbounded();
    if std::fs::create_dir_all(data_folder().join(FOLDER)).is_err() {
        return receiver;
    }
    let threads = std::thread::available_parallelism().map_or(1, |count| count.get() / 2).clamp(1, 4);
    let queue = Arc::new(Mutex::new(missing));
    for _ in 0..threads {
        let (queue, sender, characters) = (queue.clone(), sender.clone(), characters.to_owned());
        std::thread::spawn(move || {
            loop {
                let next = queue.lock().ok().and_then(|mut queue| queue.pop());
                let Some(look) = next else { break };
                let target = file(&look);
                // An enemy without a picture still has its name.
                if portrait::create(&characters, &look.model, look.parts, &target).is_ok()
                    && sender.send_blocking(target).is_err()
                {
                    break;
                }
            }
        });
    }
    receiver
}

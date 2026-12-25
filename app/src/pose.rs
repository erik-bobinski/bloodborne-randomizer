//! Reads how an enemy stands: a settled moment of its idle animation.
//!
//! Models are stored with their arms out, and snakes or flowers as straight sticks. The game bends
//! them with a skeleton and an animation, both kept in the enemy's `anibnd` file.
use std::collections::HashMap;

use anyhow::{Context as _, Result, bail, ensure};

use crate::portrait::Data;

/// A 3x4 matrix: three rows of rotation and scale, then the position.
pub type Matrix = [[f32; 4]; 3];

pub fn join(a: &Matrix, b: &Matrix) -> Matrix {
    std::array::from_fn(|row| {
        std::array::from_fn(|column| {
            (0..3).map(|k| a[row][k] * b[k][column]).sum::<f32>() + if column == 3 { a[row][3] } else { 0. }
        })
    })
}

pub fn invert(m: &Matrix) -> Option<Matrix> {
    let minor = |r: usize, c: usize| {
        let (r0, r1, c0, c1) = ((r + 1) % 3, (r + 2) % 3, (c + 1) % 3, (c + 2) % 3);
        m[r0][c0] * m[r1][c1] - m[r0][c1] * m[r1][c0]
    };
    let size: f32 = (0..3).map(|c| m[0][c] * minor(0, c)).sum();
    if size.abs() < 1e-12 {
        return None;
    }
    let mut out: Matrix = [[0.; 4]; 3];
    for r in 0..3 {
        for c in 0..3 {
            out[r][c] = minor(c, r) / size;
        }
        out[r][3] = -(0..3).map(|k| out[r][k] * m[k][3]).sum::<f32>();
    }
    Some(out)
}

#[derive(Clone, Copy)]
struct Joint {
    place: [f32; 3],
    turn: [f32; 4],
    scale: [f32; 3],
}

impl Joint {
    fn matrix(&self) -> Matrix {
        let [x, y, z, w] = self.turn;
        let rows = [
            [1. - 2. * (y * y + z * z), 2. * (x * y - z * w), 2. * (x * z + y * w)],
            [2. * (x * y + z * w), 1. - 2. * (x * x + z * z), 2. * (y * z - x * w)],
            [2. * (x * z - y * w), 2. * (y * z + x * w), 1. - 2. * (x * x + y * y)],
        ];
        std::array::from_fn(|r| {
            [rows[r][0] * self.scale[0], rows[r][1] * self.scale[1], rows[r][2] * self.scale[2], self.place[r]]
        })
    }
}

/// A Havok 2014 file: one block of data, where its pointers lead, and what it holds.
struct Havok<'a> {
    data: Data<'a>,
    pointers: HashMap<usize, usize>,
    objects: Vec<(usize, String)>,
}

impl<'a> Havok<'a> {
    fn open(raw: &'a [u8]) -> Result<Self> {
        let file = Data(raw);
        ensure!(raw.starts_with(&[0x57, 0xe0, 0xe0, 0x57]) && file.u8(16)? == 8, "not an animation file");
        let count = file.size(20)?;
        let first = 64 + usize::from(file.u16(62)?);
        let section = |index: usize| -> Result<[usize; 6]> {
            let at = first + 64 * index;
            let start = file.size(at + 20)?;
            let mut out = [start; 6];
            for (slot, value) in out.iter_mut().enumerate().skip(1) {
                *value = start + file.size(at + 20 + 4 * slot)?;
            }
            Ok(out)
        };
        let mut found = None;
        for index in 0..count {
            if file.slice(first + 64 * index, 8)? == b"__data__" {
                found = Some((index, section(index)?));
            }
        }
        let (own, [start, locals, globals, classes, end, _]) = found.context("no data")?;
        let names = section(0)?[0];
        let mut pointers = HashMap::new();
        for at in (locals..globals.saturating_sub(7)).step_by(8) {
            if file.i32(at)? >= 0 {
                pointers.insert(file.size(at)?, file.size(at + 4)?);
            }
        }
        for at in (globals..classes.saturating_sub(11)).step_by(12) {
            if file.i32(at)? >= 0 && file.size(at + 4)? == own {
                pointers.insert(file.size(at)?, file.size(at + 8)?);
            }
        }
        let mut objects = Vec::new();
        for at in (classes..end.saturating_sub(11)).step_by(12) {
            if file.i32(at)? >= 0 {
                objects.push((file.size(at)?, Self::ascii(&file, names + file.size(at + 8)?)?));
            }
        }
        Ok(Self { data: Data(file.slice(start, locals - start)?), pointers, objects })
    }
    fn ascii(data: &Data, at: usize) -> Result<String> {
        let rest = data.0.get(at..).context("short")?;
        let end = rest.iter().position(|&byte| byte == 0).context("short")?;
        Ok(String::from_utf8_lossy(&rest[..end]).into_owned())
    }
    fn object(&self, class: &str) -> Result<usize> {
        self.objects.iter().find(|(_, name)| name == class).map(|(at, _)| *at).with_context(|| format!("no {class}"))
    }
    /// Where a list starts and how many items it has.
    fn list(&self, at: usize) -> Result<(usize, usize)> {
        let count = self.data.size(at + 8)?;
        Ok(if count == 0 { (0, 0) } else { (*self.pointers.get(&at).context("lost list")?, count) })
    }
}

/// Read values one after another.
struct Reader<'a> {
    data: &'a Data<'a>,
    at: usize,
    start: usize,
}

impl Reader<'_> {
    fn align(&mut self, step: usize) {
        self.at = self.start + (self.at - self.start).next_multiple_of(step);
    }
    fn f32(&mut self) -> Result<f32> {
        self.at += 4;
        self.data.f32(self.at - 4)
    }
    /// Skip a curve's timing and return how many points it has.
    fn curve(&mut self) -> Result<usize> {
        let (points, degree) = (usize::from(self.data.u16(self.at)?) + 1, usize::from(self.data.u8(self.at + 2)?));
        self.at += 3 + points + degree + 1;
        Ok(points)
    }
    /// The end of a position or a scale. Curves end exactly on their last point, and the clips begin
    /// with the arms out, so the end is the one to show.
    fn vector(&mut self, flags: u8, wide: bool, rest: f32) -> Result<[f32; 3]> {
        let mut out = [rest; 3];
        let curved = |axis: usize| flags >> (4 + axis) & 1 == 1;
        let points = if flags & 0x70 != 0 { self.curve()? } else { 0 };
        self.align(4);
        let mut spans = [[0f32; 2]; 3];
        for axis in 0..3 {
            if curved(axis) {
                spans[axis] = [self.f32()?, self.f32()?];
            } else if flags >> axis & 1 == 1 {
                out[axis] = self.f32()?;
            }
        }
        let size = if wide { 2 } else { 1 };
        let curves = (0..3).filter(|&axis| curved(axis)).count();
        let mut at = self.at + size * curves * points.saturating_sub(1);
        self.at += size * curves * points;
        for axis in (0..3).filter(|&axis| curved(axis)) {
            let part = if wide {
                f32::from(self.data.u16(at)?) / 65535.
            } else {
                f32::from(self.data.u8(at)?) / 255.
            };
            out[axis] = spans[axis][0] + (spans[axis][1] - spans[axis][0]) * part;
            at += size;
        }
        self.align(4);
        Ok(out)
    }
    fn turn(&mut self, flags: u8, kind: u8) -> Result<[f32; 4]> {
        let (size, step) = match kind {
            0 => (4, 4),
            1 => (5, 1),
            2 => (6, 2),
            5 => (16, 4),
            _ => bail!("rotation kind {kind}"),
        };
        let points = if flags & 0xf0 != 0 {
            self.curve()?
        } else if flags & 0x0f != 0 {
            1
        } else {
            self.align(4);
            return Ok([0., 0., 0., 1.]);
        };
        self.align(step);
        let last = self.at + size * (points - 1);
        let raw = self.data.slice(last, size)?;
        let packed = raw.iter().take(8).rev().fold(0u64, |sum, &byte| sum << 8 | u64::from(byte));
        // Three numbers are stored; the largest one is worked out from them.
        let three = |values: [f32; 3], missing: usize, negative: bool| {
            let mut out = [0f32; 4];
            let mut from = values.into_iter();
            for (slot, value) in out.iter_mut().enumerate() {
                if slot != missing {
                    *value = from.next().unwrap_or_default();
                }
            }
            let rest = (1. - values.iter().map(|v| v * v).sum::<f32>()).max(0.).sqrt();
            out[missing] = if negative { -rest } else { rest };
            out
        };
        let out = match kind {
            1 => three(
                std::array::from_fn(|i| ((packed >> (12 * i) & 0xfff) as f32 - 2047.) * 0.000_345_436),
                (packed >> 36 & 3) as usize,
                packed >> 38 & 1 == 1,
            ),
            2 => three(
                std::array::from_fn(|i| ((packed >> (16 * i) & 0x7fff) as f32 - 16383.) * 0.000_043_161),
                ((packed >> 30 & 2) | (packed >> 15 & 1)) as usize,
                packed >> 47 & 1 == 1,
            ),
            5 => [0, 4, 8, 12].map(|i| self.data.f32(last + i).unwrap_or_default()),
            _ => {
                let word = packed as u32;
                let radius = ((word >> 18 & 0x3ff) as f32 / 1023.).powi(2);
                let radius = 1. - radius;
                let value = (word & 0x3ffff) as f32;
                let mut phi = value.sqrt().floor();
                let mut theta = 0.;
                if phi > 0. {
                    theta = std::f32::consts::FRAC_PI_4 * (value - phi * phi) / phi;
                    phi *= std::f32::consts::FRAC_PI_2 / 511.;
                }
                let size = (1. - radius * radius).max(0.).sqrt();
                let parts = [size * phi.sin() * theta.cos(), size * phi.sin() * theta.sin(), size * phi.cos(), radius];
                std::array::from_fn(|i| if word >> (28 + i) & 1 == 1 { -parts[i] } else { parts[i] })
            }
        };
        self.at += size * points;
        self.align(4);
        Ok(out)
    }
}

/// Where each bone is at the end of the first stretch of an animation.
pub fn stance(skeleton: &[u8], animation: &[u8]) -> Result<HashMap<String, Matrix>> {
    let body = Havok::open(skeleton)?;
    let at = body.object("hkaSkeleton")?;
    let (parents, count) = body.list(at + 0x18)?;
    let (bones, named) = body.list(at + 0x28)?;
    let (rest, posed) = body.list(at + 0x38)?;
    ensure!(count == named && count == posed, "uneven skeleton");
    let mut joints = Vec::with_capacity(count);
    for bone in 0..count {
        let at = rest + 48 * bone;
        let read = |at: usize| body.data.f32(at);
        joints.push(Joint {
            place: body.data.vec3(at)?,
            turn: [read(at + 16)?, read(at + 20)?, read(at + 24)?, read(at + 28)?],
            scale: body.data.vec3(at + 32)?,
        });
    }
    let motion = Havok::open(animation)?;
    let (tracks, bound) = motion.list(motion.object("hkaAnimationBinding")? + 0x20)?;
    let at = motion.object("hkaSplineCompressedAnimation")?;
    let (moving, extra) = (motion.data.size(at + 0x14)?, motion.data.size(at + 0x18)?);
    ensure!(moving > 0, "nothing moves");
    let (start, _) = motion.list(at + 0x98)?;
    let mut reader = Reader { data: &motion.data, at: start + 4 * moving + extra, start };
    reader.align(4);
    for track in 0..moving {
        let [kinds, place, turn, scale]: [u8; 4] = motion.data.bytes(start + 4 * track)?;
        let joint = Joint {
            place: reader.vector(place, kinds & 3 == 1, 0.)?,
            turn: reader.turn(turn, kinds >> 2 & 15)?,
            scale: reader.vector(scale, kinds >> 6 & 3 == 1, 1.)?,
        };
        let bone = if bound == 0 { track } else { usize::from(motion.data.u16(tracks + 2 * track.min(bound - 1))?) };
        if let Some(slot) = joints.get_mut(bone) {
            *slot = joint;
        }
    }
    let mut placed: Vec<Matrix> = Vec::with_capacity(count);
    let mut found = HashMap::new();
    for (bone, joint) in joints.iter().enumerate() {
        let own = joint.matrix();
        let parent = usize::try_from(body.data.i16(parents + 2 * bone)?).ok();
        let parent = parent.and_then(|parent| placed.get(parent));
        let mut full = parent.map_or(own, |parent| join(parent, &own));
        if !full.iter().flatten().all(|value| value.is_finite() && value.abs() < 1e4) {
            full = *parent.context("broken stance")?;
        }
        placed.push(full);
        let name = *body.pointers.get(&(bones + 16 * bone)).context("unnamed bone")?;
        found.insert(Havok::ascii(&body.data, name)?, full);
    }
    Ok(found)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn inverting_a_bone_undoes_it() {
        let bone = Joint { place: [1., -2., 3.], turn: [0.5, 0.5, 0.5, 0.5], scale: [2., 1., 0.5] }.matrix();
        let back = join(&bone, &invert(&bone).unwrap());
        for (r, row) in back.iter().enumerate() {
            for (c, value) in row.iter().enumerate() {
                assert!((value - if r == c { 1. } else { 0. }).abs() < 1e-5);
            }
        }
        assert!(invert(&[[0.; 4]; 3]).is_none());
    }

    #[test]
    fn damaged_files_are_refused_without_crashing() {
        let mut raw = vec![0u8; 512];
        raw[..4].copy_from_slice(&[0x57, 0xe0, 0xe0, 0x57]);
        raw[16] = 8;
        assert!(stance(&raw, &raw).is_err());
        raw[20] = 3;
        for fill in [1u8, 0x7f, 0xff] {
            raw[64..].fill(fill);
            assert!(stance(&raw, &raw).is_err());
        }
        assert!(stance(&[], b"short").is_err());
    }
}

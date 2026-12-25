//! Draws a small picture of an enemy from the player's own game files.
//!
//! Nothing is downloaded or shipped: the model and its textures are read from the game's `chr`
//! folder, drawn once on the CPU, and kept as a PNG in the app's data folder.
use std::{collections::HashMap, io::Read, path::Path};

use anyhow::{Context as _, Result, bail, ensure};

use crate::pose::{self, Matrix};

/// Twice the size of a card's picture, so it stays sharp when shrunk.
pub const SIZE: usize = 184;
const SAMPLES: usize = 4;
/// Textures larger than this are read from a smaller copy the game stores with them.
const TEXTURE_LIMIT: usize = 512;

pub struct Data<'a>(pub &'a [u8]);

impl<'a> Data<'a> {
    pub fn bytes<const N: usize>(&self, at: usize) -> Result<[u8; N]> {
        let end = at.checked_add(N).context("offset overflow")?;
        Ok(self.0.get(at..end).context("the file is cut short")?.try_into()?)
    }
    pub fn u8(&self, at: usize) -> Result<u8> {
        Ok(self.bytes::<1>(at)?[0])
    }
    pub fn i16(&self, at: usize) -> Result<i16> {
        Ok(i16::from_le_bytes(self.bytes(at)?))
    }
    pub fn u16(&self, at: usize) -> Result<u16> {
        Ok(u16::from_le_bytes(self.bytes(at)?))
    }
    pub fn i32(&self, at: usize) -> Result<i32> {
        Ok(i32::from_le_bytes(self.bytes(at)?))
    }
    /// A count or offset, which is never negative or beyond the file.
    pub fn size(&self, at: usize) -> Result<usize> {
        let value = usize::try_from(self.i32(at)?).context("negative size")?;
        ensure!(value <= self.0.len(), "size beyond the file");
        Ok(value)
    }
    fn long(&self, at: usize) -> Result<usize> {
        let value = usize::try_from(i64::from_le_bytes(self.bytes(at)?))?;
        ensure!(value <= self.0.len(), "offset beyond the file");
        Ok(value)
    }
    pub fn f32(&self, at: usize) -> Result<f32> {
        Ok(f32::from_le_bytes(self.bytes(at)?))
    }
    pub fn vec3(&self, at: usize) -> Result<Vec3> {
        Ok([self.f32(at)?, self.f32(at + 4)?, self.f32(at + 8)?])
    }
    fn text(&self, mut at: usize) -> Result<String> {
        let mut units = Vec::new();
        loop {
            match self.u16(at)? {
                0 => return Ok(String::from_utf16_lossy(&units)),
                unit => units.push(unit),
            }
            at += 2;
        }
    }
    pub fn slice(&self, at: usize, length: usize) -> Result<&'a [u8]> {
        self.0.get(at..at.checked_add(length).context("offset overflow")?).context("the file is cut short")
    }
}

type Vec3 = [f32; 3];
fn sub(a: Vec3, b: Vec3) -> Vec3 {
    [a[0] - b[0], a[1] - b[1], a[2] - b[2]]
}
fn dot(a: Vec3, b: Vec3) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
}
fn cross(a: Vec3, b: Vec3) -> Vec3 {
    [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]
}
fn unit(a: Vec3) -> Vec3 {
    let length = dot(a, a).sqrt().max(1e-9);
    [a[0] / length, a[1] / length, a[2] / length]
}

fn unpack(raw: &[u8]) -> Result<Vec<u8>> {
    let find = |tag: &[u8]| raw.windows(4).take(256).position(|part| part == tag);
    ensure!(raw.starts_with(b"DCX\0") && find(b"DFLT").is_some(), "not a compressed game file");
    let (sizes, tail) = (find(b"DCS\0").context("DCS")?, find(b"DCA\0").context("DCA")?);
    let big = |at: usize| -> Result<usize> {
        Ok(u32::from_be_bytes(raw.get(at..at + 4).context("short")?.try_into()?) as usize)
    };
    let (full, start) = (big(sizes + 4)?, tail + big(tail + 4)?);
    let mut out = Vec::with_capacity(full.min(256 << 20));
    flate2::read::ZlibDecoder::new(raw.get(start..).context("short")?).read_to_end(&mut out)?;
    ensure!(out.len() == full, "wrong size after unpacking");
    Ok(out)
}

/// Feelers that only come out in an attack, and the Orphan of Kos' cord. The game bends these as it
/// runs; on their own they stretch so far that the rest would be tiny.
const STRETCHED: [&str; 2] = ["syokusyu", "c4540_weapon"];

struct Texture {
    width: usize,
    height: usize,
    pixels: Vec<[u8; 4]>,
    cut_out: bool,
}

impl Texture {
    fn at(&self, u: f32, v: f32) -> [f32; 4] {
        let wrap = |value: f32, size: usize| {
            let place = (value - value.floor()) * size as f32 - 0.5;
            let low = place.floor();
            let index = |i: f32| (i as isize).rem_euclid(size as isize) as usize;
            (index(low), index(low + 1.), place - low)
        };
        let ((x0, x1, fx), (y0, y1, fy)) = (wrap(u, self.width), wrap(v, self.height));
        let pixel = |x: usize, y: usize| self.pixels[y * self.width + x].map(f32::from);
        let (a, b, c, d) = (pixel(x0, y0), pixel(x1, y0), pixel(x0, y1), pixel(x1, y1));
        std::array::from_fn(|i| {
            let (top, low) = (a[i] + (b[i] - a[i]) * fx, c[i] + (d[i] - c[i]) * fx);
            (top + (low - top) * fy) / 255.
        })
    }
}

/// Read a texture pack made for the console, whose blocks are stored in 8x8 Morton tiles.
fn textures(raw: &[u8]) -> Result<HashMap<String, Texture>> {
    let data = Data(raw);
    ensure!(raw.starts_with(b"TPF\0") && data.u8(12)? == 4, "not a console texture pack");
    let mut found = HashMap::new();
    for index in 0..data.size(8)? {
        let entry = 16 + 36 * index;
        let name = data.text(data.size(entry + 24)?)?.to_lowercase();
        // Only colour maps are drawn.
        if !name.ends_with("_a") && !name.ends_with("_a_l") && !name.contains("_a_") {
            continue;
        }
        if let Ok(texture) = texture(&data, entry) {
            found.insert(name, texture);
        }
    }
    Ok(found)
}

fn texture(data: &Data, entry: usize) -> Result<Texture> {
    let (offset, length) = (data.size(entry)?, data.size(entry + 4)?);
    let (mips, flags) = (data.u8(entry + 10)?, data.u8(entry + 11)?);
    ensure!(flags == 0, "packed texture");
    let mut width = usize::try_from(data.i16(entry + 12)?)?;
    let mut height = usize::try_from(data.i16(entry + 14)?)?;
    let format = data.i32(entry + 32)?;
    let block = match format {
        70..=72 => 8,
        76..=78 | 97..=99 => 16,
        _ => bail!("texture format {format}"),
    };
    let raw = data.slice(offset, length)?;
    let tiled = |size: usize| size.div_ceil(4).next_multiple_of(8);
    let mut start = 0;
    for _ in 1..mips.max(1) {
        if width.max(height) <= TEXTURE_LIMIT {
            break;
        }
        start += tiled(width) * tiled(height) * block;
        (width, height) = ((width / 2).max(1), (height / 2).max(1));
    }
    let (across, down) = (width.div_ceil(4), height.div_ceil(4));
    let mut pixels = vec![[0u8; 4]; width * height];
    let mut source = raw.get(start..).context("short texture")?.chunks_exact(block);
    let spread = |tile: usize| (0..3).fold(0, |sum, bit| sum | ((tile >> (2 * bit)) & 1) << bit);
    for tile_y in (0..tiled(height)).step_by(8) {
        for tile_x in (0..tiled(width)).step_by(8) {
            for tile in 0..64 {
                let packed = source.next().context("short texture")?;
                let (x, y) = (tile_x + spread(tile), tile_y + spread(tile >> 1));
                if x >= across || y >= down {
                    continue;
                }
                let mut colors = [0u8; 64];
                match format {
                    70..=72 => bcdec_rs::bc1(packed, &mut colors, 16),
                    76..=78 => bcdec_rs::bc3(packed, &mut colors, 16),
                    _ => bcdec_rs::bc7(packed, &mut colors, 16),
                }
                for (index, color) in colors.chunks_exact(4).enumerate() {
                    let (px, py) = (4 * x + index % 4, 4 * y + index / 4);
                    if px < width && py < height {
                        pixels[py * width + px] = color.try_into()?;
                    }
                }
            }
        }
    }
    let clear = pixels.iter().filter(|pixel| pixel[3] < 64).count();
    // A map that is clear everywhere uses its alpha for something else.
    let cut_out = clear > 0 && clear * 1000 < pixels.len() * 995;
    Ok(Texture { width, height, pixels, cut_out })
}

#[derive(Clone, Copy, Default)]
struct Vertex {
    place: Vec3,
    normal: Vec3,
    uv: [f32; 2],
}

struct Part {
    vertices: Vec<Vertex>,
    triangles: Vec<[u32; 3]>,
    texture: Option<String>,
    /// The character file whose folder the texture was made in, such as `c1099`.
    holder: Option<String>,
}

fn place(m: &Matrix, v: Vec3, w: f32) -> Vec3 {
    std::array::from_fn(|r| m[r][0] * v[0] + m[r][1] * v[1] + m[r][2] * v[2] + m[r][3] * w)
}

/// Where each bone is in the stored model, and where it is in the stance.
fn bone_matrices(
    data: &Data, first: usize, count: usize, stance: &HashMap<String, Matrix>,
) -> Result<Vec<(Matrix, Matrix)>> {
    let mut found: Vec<(Matrix, Matrix)> = Vec::with_capacity(count);
    for index in 0..count {
        let at = first + 128 * index;
        let (t, r, s) = (data.vec3(at)?, data.vec3(at + 16)?, data.vec3(at + 32)?);
        let parent = data.i16(at + 28)?;
        let ((sx, cx), (sy, cy), (sz, cz)) = (r[0].sin_cos(), r[1].sin_cos(), r[2].sin_cos());
        // Rotation order X, Z, Y, as the game's own tools apply it.
        let own: Matrix = [
            [cy * cz * s[0], (sx * sy - cx * cy * sz) * s[1], (cx * sy + cy * sx * sz) * s[2], t[0]],
            [sz * s[0], cx * cz * s[1], -cz * sx * s[2], t[1]],
            [-cz * sy * s[0], (cy * sx + cx * sy * sz) * s[1], (cx * cy - sx * sy * sz) * s[2], t[2]],
        ];
        let parent = usize::try_from(parent).ok().filter(|&parent| parent < index);
        let full = parent.map_or(own, |parent| pose::join(&found[parent].0, &own));
        let name = data.text(data.size(at + 12)?)?;
        let stands = match (stance.get(&name), parent) {
            (Some(place), _) => *place,
            (None, Some(parent)) => pose::join(&found[parent].1, &own),
            (None, None) => own,
        };
        found.push((full, stands));
    }
    Ok(found)
}

/// Read the parts of a model that an enemy with these switches shows.
fn model(raw: &[u8], switches: u32, stance: &HashMap<String, Matrix>) -> Result<Vec<Part>> {
    let data = Data(raw);
    ensure!(raw.starts_with(b"FLVER\0L\0"), "not a model");
    let base = data.size(12)?;
    let [points, materials, bones, meshes, buffers] =
        [20, 24, 28, 32, 36].map(|at| data.size(at).unwrap_or(0));
    let (face_sets, layouts) = (data.size(0x50)?, data.size(0x54)?);
    let material_at = 128 + 64 * points;
    let bone_at = material_at + 32 * materials;
    let mesh_at = bone_at + 128 * bones;
    let face_at = mesh_at + 48 * meshes;
    let buffer_at = face_at + 32 * face_sets;
    let layout_at = buffer_at + 32 * buffers;
    let texture_at = layout_at + 16 * layouts;
    let matrices = bone_matrices(&data, bone_at, bones, stance)?;
    let moves: Vec<Option<Matrix>> =
        matrices.iter().map(|(rest, stands)| Some(pose::join(stands, &pose::invert(rest)?))).collect();
    let mut parts = Vec::new();
    for index in 0..meshes {
        let mesh = mesh_at + 48 * index;
        let material = material_at + 32 * data.size(mesh + 4)?;
        let name = data.text(data.size(material)?)?;
        // A name such as "#05#Hat" belongs to switch 5.
        if let Some(switch) = name.strip_prefix('#').and_then(|rest| rest.split('#').next()?.parse::<u32>().ok())
            && switch < 32
            && switches >> switch & 1 == 0
        {
            continue;
        }
        let kind = data.text(data.size(material + 4)?)?.to_lowercase();
        if kind.contains("shadow") || kind.contains("ghost") {
            continue;
        }
        let (mut texture, mut holder, mut hidden) = (None, None, false);
        for entry in 0..data.size(material + 8)? {
            let at = texture_at + 32 * (data.size(material + 12)? + entry);
            if data.text(data.size(at + 4)?)?.contains("DiffuseTexture") && texture.is_none() {
                let path = data.text(data.size(at)?)?.to_lowercase();
                let file = path.rsplit('\\').next().unwrap_or_default();
                texture = file.rsplit_once('.').map(|(stem, _)| stem.to_owned());
                hidden |= STRETCHED.iter().any(|name| file.contains(name));
                holder = path.split('\\').rev().skip(1).find(|folder| is_model(folder)).map(str::to_owned);
            }
        }
        if hidden {
            continue;
        }
        let skinned = data.u8(mesh)? == 1;
        let (used, used_at) = (data.size(mesh + 20)?, data.size(mesh + 28)?);
        let bone = |index: usize| -> Result<usize> {
            Ok(if index < used { data.size(used_at + 4 * index)? } else { index })
        };
        let mut vertices: Vec<Vertex> = Vec::new();
        let mut holds: Vec<([usize; 4], [f32; 4])> = Vec::new();
        for slot in 0..data.size(mesh + 40)? {
            let buffer = buffer_at + 32 * data.size(data.size(mesh + 44)? + 4 * slot)?;
            let (layout, stride, count) =
                (data.size(buffer + 4)?, data.size(buffer + 8)?, data.size(buffer + 12)?);
            let start = base + data.size(buffer + 28)?;
            vertices.resize(count.max(vertices.len()), Vertex::default());
            holds.resize(vertices.len(), Default::default());
            let layout = layout_at + 16 * layout;
            for member in 0..data.size(layout)? {
                let member = data.size(layout + 12)? + 20 * member;
                let (offset, shape, meaning, which) = (
                    data.size(member + 4)?, data.i32(member + 8)?, data.i32(member + 12)?, data.i32(member + 16)?,
                );
                for (number, vertex) in vertices.iter_mut().enumerate().take(count) {
                    let at = start + stride * number + offset;
                    match (meaning, shape, which) {
                        (0, 2 | 3, 0) => vertex.place = data.vec3(at)?,
                        (3, 16 | 17 | 19 | 47, 0) => {
                            let packed: [u8; 4] = data.bytes(at)?;
                            vertex.normal = std::array::from_fn(|i| (f32::from(packed[i]) - 127.) / 127.);
                            if !skinned && let Some((_, stands)) = matrices.get(usize::from(packed[3])) {
                                vertex.place = place(stands, vertex.place, 1.);
                                vertex.normal = place(stands, vertex.normal, 0.);
                            }
                        }
                        (1, 16 | 19, 0) => {
                            let full = if shape == 16 { 127. } else { 255. };
                            holds[number].1 = data.bytes::<4>(at)?.map(|part| f32::from(part) / full);
                        }
                        (1, 22 | 26, 0) => {
                            for part in 0..4 {
                                holds[number].1[part] = f32::from(data.i16(at + 2 * part)?) / 32767.;
                            }
                        }
                        (2, 17 | 47, 0) => {
                            for (part, index) in data.bytes::<4>(at)?.into_iter().enumerate() {
                                holds[number].0[part] = bone(usize::from(index))?;
                            }
                        }
                        (2, 24, 0) => {
                            for part in 0..4 {
                                holds[number].0[part] = bone(usize::from(data.u16(at + 2 * part)?))?;
                            }
                        }
                        (5, 21 | 22 | 18, 0) => {
                            vertex.uv = [f32::from(data.i16(at)?) / 2048., f32::from(data.i16(at + 2)?) / 2048.];
                        }
                        _ => {}
                    }
                }
            }
        }
        if skinned {
            for (vertex, (bones, weights)) in vertices.iter_mut().zip(&holds) {
                let (mut spot, mut normal, mut total) = ([0f32; 3], [0f32; 3], 0.);
                for (&bone, &weight) in bones.iter().zip(weights) {
                    if weight > 0. && let Some(Some(way)) = moves.get(bone) {
                        let (p, n) = (place(way, vertex.place, 1.), place(way, vertex.normal, 0.));
                        for axis in 0..3 {
                            spot[axis] += p[axis] * weight;
                            normal[axis] += n[axis] * weight;
                        }
                        total += weight;
                    }
                }
                if total > 0. {
                    (vertex.place, vertex.normal) = (spot.map(|value| value / total), normal);
                }
            }
        }
        let mut triangles = Vec::new();
        for slot in 0..data.size(mesh + 32)? {
            let set = face_at + 32 * data.size(data.size(mesh + 36)? + 4 * slot)?;
            // Other sets are simpler copies for enemies far away.
            if data.i32(set)? != 0 {
                continue;
            }
            let (count, start) = (data.size(set + 8)?, base + data.size(set + 12)?);
            let wide = data.i32(set + 24)? == 32;
            let corner = |i: usize| -> Result<u32> {
                Ok(if wide { data.i32(start + 4 * i)? as u32 } else { u32::from(data.u16(start + 2 * i)?) })
            };
            if data.u8(set + 4)? == 0 {
                for i in (0..count - count % 3).step_by(3) {
                    triangles.push([corner(i)?, corner(i + 1)?, corner(i + 2)?]);
                }
            } else {
                for i in 0..count.saturating_sub(2) {
                    let [a, b, c] = [corner(i)?, corner(i + 1)?, corner(i + 2)?];
                    if a != b && b != c && a != c {
                        triangles.push(if i % 2 == 0 { [a, b, c] } else { [b, a, c] });
                    }
                }
            }
        }
        triangles.retain(|t| t.iter().all(|&corner| (corner as usize) < vertices.len()));
        parts.push(Part { vertices, triangles, texture, holder });
    }
    ensure!(parts.iter().any(|part| !part.triangles.is_empty()), "nothing to draw");
    // The game lets long hair and chains fall to the ground. Press them onto it.
    let points = || parts.iter().flat_map(|part| &part.vertices).map(|vertex| vertex.place[1]);
    if points().filter(|&height| height < 0.).count() * 3 < points().count() {
        for vertex in parts.iter_mut().flat_map(|part| &mut part.vertices) {
            vertex.place[1] = vertex.place[1].max(0.);
        }
    }
    Ok(parts)
}

/// Draw the parts from slightly above and to the side, on a clear background.
fn draw(parts: &[Part], textures: &HashMap<String, Texture>) -> Vec<u8> {
    let (yaw, pitch) = (0.5f32, 0.14f32);
    let turn = |v: Vec3| -> Vec3 {
        let (x, z) = (v[0] * yaw.cos() + v[2] * yaw.sin(), v[2] * yaw.cos() - v[0] * yaw.sin());
        [x, v[1] * pitch.cos() - z * pitch.sin(), v[1] * pitch.sin() + z * pitch.cos()]
    };
    let side = SIZE * SAMPLES;
    let used = || parts.iter().flat_map(|p| p.triangles.iter().flatten().map(|&i| turn(p.vertices[i as usize].place)));
    let mut low = [f32::MAX; 3];
    let mut high = [f32::MIN; 3];
    for point in used() {
        for axis in 0..3 {
            low[axis] = low[axis].min(point[axis]);
            high[axis] = high[axis].max(point[axis]);
        }
    }
    let scale = side as f32 * 0.94 / (high[0] - low[0]).max(high[1] - low[1]).max(1e-3);
    let middle = [(low[0] + high[0]) / 2., (low[1] + high[1]) / 2.];
    let mut depth = vec![f32::MAX; side * side];
    let mut color = vec![[0f32; 4]; side * side];
    let (key, fill) = (unit([-0.45, 0.65, -0.75]), unit([0.9, 0.15, -0.3]));
    for part in parts {
        let texture = part.texture.as_ref().and_then(|name| textures.get(name));
        for corners in &part.triangles {
            let v = corners.map(|i| part.vertices[i as usize]);
            let world = v.map(|v| turn(v.place));
            let p = world.map(|p| {
                [(p[0] - middle[0]) * scale + side as f32 / 2., side as f32 / 2. - (p[1] - middle[1]) * scale, p[2]]
            });
            let area = (p[1][0] - p[0][0]) * (p[2][1] - p[0][1]) - (p[2][0] - p[0][0]) * (p[1][1] - p[0][1]);
            if area.abs() < 1e-6 {
                continue;
            }
            let face = unit(cross(sub(world[1], world[0]), sub(world[2], world[0])));
            let bound = |axis: usize| {
                let values = p.map(|p| p[axis]);
                let low = values.iter().copied().fold(f32::MAX, f32::min).floor().max(0.) as usize;
                let high = values.iter().copied().fold(f32::MIN, f32::max).ceil().min(side as f32 - 1.).max(0.) as usize;
                low..=high
            };
            for y in bound(1) {
                for x in bound(0) {
                    let (px, py) = (x as f32 + 0.5, y as f32 + 0.5);
                    let edge = |a: [f32; 3], b: [f32; 3]| (b[0] - a[0]) * (py - a[1]) - (b[1] - a[1]) * (px - a[0]);
                    let weights = [edge(p[1], p[2]) / area, edge(p[2], p[0]) / area, edge(p[0], p[1]) / area];
                    if weights.iter().any(|&weight| weight < 0.) {
                        continue;
                    }
                    let z: f32 = (0..3).map(|i| weights[i] * p[i][2]).sum();
                    let pixel = y * side + x;
                    if z >= depth[pixel] {
                        continue;
                    }
                    let mix = |pick: fn(&Vertex) -> f32| (0..3).map(|i| weights[i] * pick(&v[i])).sum::<f32>();
                    let mut base = [0.42, 0.4, 0.38];
                    if let Some(texture) = texture {
                        let sample = texture.at(mix(|v| v.uv[0]), mix(|v| v.uv[1]));
                        if texture.cut_out && sample[3] < 0.3 {
                            continue;
                        }
                        base = [sample[0], sample[1], sample[2]];
                    }
                    let mut normal = turn([mix(|v| v.normal[0]), mix(|v| v.normal[1]), mix(|v| v.normal[2])]);
                    if dot(normal, normal) < 0.05 {
                        normal = face;
                    }
                    normal = unit(normal);
                    if normal[2] > 0. {
                        normal = normal.map(|n| -n);
                    }
                    // The game's textures are dark and lit by its world, so lift them for a small picture.
                    let light = 0.5 + 1.35 * dot(normal, key).max(0.) + 0.5 * dot(normal, fill).max(0.);
                    let rim = (1. + normal[2]).max(0.).powi(3) * 0.18;
                    depth[pixel] = z;
                    color[pixel] = [
                        base[0].powf(0.8) * light + rim,
                        base[1].powf(0.8) * light + rim,
                        base[2].powf(0.8) * light + rim,
                        1.,
                    ];
                }
            }
        }
    }
    // Bring black robes and white dresses toward the same brightness, so every picture is readable.
    let (mut sum, mut count) = (0f32, 0f32);
    for pixel in color.iter().filter(|pixel| pixel[3] > 0.) {
        sum += 0.3 * pixel[0] + 0.59 * pixel[1] + 0.11 * pixel[2];
        count += 1.;
    }
    let gain = (0.4 / (sum / count.max(1.)).max(0.01)).powf(0.7).clamp(0.6, 3.);
    let mut out = Vec::with_capacity(SIZE * SIZE * 4);
    for y in 0..SIZE {
        for x in 0..SIZE {
            let mut sum = [0f32; 4];
            for sample in 0..SAMPLES * SAMPLES {
                let from = color[(y * SAMPLES + sample / SAMPLES) * side + x * SAMPLES + sample % SAMPLES];
                for channel in 0..3 {
                    sum[channel] += (from[channel] * gain).min(1.) * from[3];
                }
                sum[3] += from[3];
            }
            let alpha = sum[3] / (SAMPLES * SAMPLES) as f32;
            out.extend((0..3).map(|c| (sum[c] / sum[3].max(1e-6) * 255.).round() as u8));
            out.push((alpha * 255.).round() as u8);
        }
    }
    out
}

fn is_model(name: &str) -> bool {
    name.len() == 5 && name.starts_with('c') && name[1..].bytes().all(|byte| byte.is_ascii_digit())
}

/// The files packed in one of the game's archives, with their numbers.
fn packed(archive: &[u8]) -> Result<Vec<(i32, &[u8])>> {
    let data = Data(archive);
    ensure!(archive.starts_with(b"BND4"), "not an archive");
    (0..data.size(12)?)
        .map(|index| {
            let entry = 64 + 36 * index;
            Ok((data.i32(entry + 28)?, data.slice(data.size(entry + 24)?, data.long(entry + 8)?)?))
        })
        .collect()
}

/// How the enemy stands when idle. Copies of an enemy share the animations of the first one.
fn stance(characters: &Path, name: &str) -> Result<HashMap<String, Matrix>> {
    const SKELETON: i32 = 1_000_000;
    const IDLE: i32 = 1_000_000_000;
    let own = characters.join(format!("{name}.anibnd.dcx"));
    let file = if own.exists() { own } else { characters.join(format!("{}0.anibnd.dcx", &name[..4])) };
    let archive = unpack(&std::fs::read(file)?)?;
    let files = packed(&archive)?;
    let find = |number: i32| files.iter().find(|(id, _)| *id == number).map(|(_, content)| *content);
    pose::stance(find(SKELETON).context("no skeleton")?, find(IDLE).context("no idle animation")?)
}

/// Draw `model` (such as `c2560`) from the game's `chr` folder into a PNG file.
pub fn create(characters: &Path, name: &str, switches: u32, target: &Path) -> Result<()> {
    ensure!(is_model(name), "not an enemy name");
    let archive = unpack(&std::fs::read(characters.join(format!("{name}.chrbnd.dcx")))?)?;
    let files = packed(&archive)?;
    // Without a stance the model is still recognisable, only stiff.
    let stance = stance(characters, name).unwrap_or_default();
    let flver = files.iter().find(|(_, content)| content.starts_with(b"FLVER\0")).context("no model")?;
    let parts = model(flver.1, switches, &stance)?;
    let mut colors = HashMap::new();
    for (_, content) in files.iter().filter(|(_, content)| content.starts_with(b"TPF\0")) {
        colors.extend(textures(content)?);
    }
    let missing = |colors: &HashMap<String, Texture>| {
        parts.iter().any(|part| part.texture.as_ref().is_some_and(|name| !colors.contains_key(name)))
    };
    // Some large enemies keep their textures in a second file.
    if missing(&colors) {
        for extra in [format!("{name}_2.tpf.dcx"), format!("{name}.tpf.dcx")] {
            if let Ok(raw) = std::fs::read(characters.join(extra)) {
                colors.extend(textures(&unpack(&raw)?)?);
            }
        }
    }
    // Enemies that come in several versions share one file of textures, whose number ends in 9.
    let mut holders: Vec<String> = parts
        .iter()
        .filter(|part| part.texture.as_ref().is_some_and(|name| !colors.contains_key(name)))
        .flat_map(|part| {
            // The texture's own name begins with the enemy it was first made for.
            let first = part.texture.as_ref().and_then(|name| name.get(..5)).filter(|name| is_model(name));
            [part.holder.as_deref(), first].into_iter().flatten()
        })
        .flat_map(|holder| [holder.to_owned(), format!("{}9", &holder[..4])])
        .collect();
    holders.sort();
    holders.dedup();
    for holder in holders {
        if let Ok(raw) = std::fs::read(characters.join(format!("{holder}.chrbnd.dcx"))) {
            for (_, content) in packed(&unpack(&raw)?)?.into_iter().filter(|(_, c)| c.starts_with(b"TPF\0")) {
                colors.extend(textures(content)?);
            }
        }
    }
    let pixels = draw(&parts, &colors);
    let image = image::RgbaImage::from_raw(SIZE as u32, SIZE as u32, pixels).context("picture size")?;
    let staged = target.with_extension("tmp");
    image.save_with_format(&staged, image::ImageFormat::Png)?;
    std::fs::rename(staged, target)?;
    Ok(())
}

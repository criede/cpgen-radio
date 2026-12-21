//! Terrain-aware path-loss physics, ported from `python/radiohorizon.py`'s `calculate()`.
//!
//! Trimmed to exactly what the precompute cache stores: `free_space_loss_db +
//! diffraction_loss_db`. The Python original also computes `DirectionResult`
//! (received power/margin/quality per direction) and a full `TerrainSample` profile, but
//! those depend on `RadioStation` (EIRP/gain/sensitivity) and `include_profile`, neither of
//! which affects the two summed fields actually cached (confirmed by reading
//! `radiohorizon.calculate()`: `free_space_loss_db`/`diffraction_loss_db` are computed
//! before `station_a`/`station_b` are ever consulted) - so this port omits RadioStation
//! entirely rather than port dead code.

use anyhow::{ensure, Context, Result};
use copernicus_dem::CopernicusDem;

pub const EARTH_RADIUS_M: f64 = 6_371_000.0;
pub const EFFECTIVE_EARTH_RADIUS_FACTOR: f64 = 4.0 / 3.0;
pub const LIGHT_SPEED_M_S: f64 = 299_792_458.0;

/// Entspricht Python's `meters_to_mm()` - kanonische Integer-Millimeter fuer Cache-Keys.
pub fn meters_to_mm(value_m: f64) -> i64 {
    (value_m * 1000.0).round() as i64
}

pub fn mm_to_meters(value_mm: i64) -> f64 {
    value_mm as f64 / 1000.0
}

/// Entspricht Python's `distance_m()` (Haversine).
pub fn distance_m(lat1: f64, lon1: f64, lat2: f64, lon2: f64) -> f64 {
    let lat1 = lat1.to_radians();
    let lat2 = lat2.to_radians();
    let dlat = lat2 - lat1;
    let dlon = (lon2 - lon1).to_radians();
    let h = (dlat / 2.0).sin().powi(2) + lat1.cos() * lat2.cos() * (dlon / 2.0).sin().powi(2);
    2.0 * EARTH_RADIUS_M * h.sqrt().min(1.0).asin()
}

/// Entspricht Python's `geometric_radio_horizon_distance_m()`.
/// Absolute heights below sea level lower the reference sphere to the lower endpoint
/// (longer horizon, still conservative) - see the Python docstring.
pub fn geometric_radio_horizon_distance_m(height_a_m: f64, height_b_m: f64) -> f64 {
    let reference_m = 0.0_f64.min(height_a_m).min(height_b_m);
    let (height_a_m, height_b_m) = (height_a_m - reference_m, height_b_m - reference_m);
    let effective_radius = EARTH_RADIUS_M * EFFECTIVE_EARTH_RADIUS_FACTOR;
    (2.0 * effective_radius * height_a_m).sqrt() + (2.0 * effective_radius * height_b_m).sqrt()
}

fn knife_edge_loss_db(v: f64) -> f64 {
    if v <= -0.78 {
        return 0.0;
    }
    6.9 + 20.0 * (((v - 0.1).powi(2) + 1.0).sqrt() + v - 0.1).log10()
}

/// Entspricht Python's `_best_diffraction_edge()` 1:1 - findet unter `crest_indices` (Positionen
/// strikt zwischen `start_pos`/`end_pos`) denjenigen Punkt mit dem hoechsten ITU-R-P.526-
/// Beugungsparameter v gegenueber der direkten Linie zwischen `crest_indices[start_pos]` und
/// `crest_indices[end_pos]`. `None` als zweiter Rueckgabewert, wenn `end_pos - start_pos < 2`
/// (kein Punkt liegt echt dazwischen - keine Kante auf diesem Teilpfad).
fn best_diffraction_edge(
    crest_indices: &[usize],
    start_pos: usize,
    end_pos: usize,
    distances_m: &[f64],
    effective_heights_m: &[f64],
    wavelength_m: f64,
) -> (f64, Option<usize>) {
    let source_start = crest_indices[start_pos];
    let source_end = crest_indices[end_pos];
    let path_length = distances_m[source_end] - distances_m[source_start];
    let mut best_v = f64::NEG_INFINITY;
    let mut best_pos: Option<usize> = None;
    for pos in (start_pos + 1)..end_pos {
        let source_index = crest_indices[pos];
        let d1 = distances_m[source_index] - distances_m[source_start];
        let d2 = distances_m[source_end] - distances_m[source_index];
        let line_height = effective_heights_m[source_start]
            + (effective_heights_m[source_end] - effective_heights_m[source_start]) * d1 / path_length;
        let height = effective_heights_m[source_index] - line_height;
        let v = height * (2.0 * path_length / (wavelength_m * d1 * d2)).sqrt();
        if v > best_v {
            best_v = v;
            best_pos = Some(pos);
        }
    }
    (best_v, best_pos)
}

/// Entspricht Python's `_deygout_diffraction_loss_db()` 1:1 - ITU-R P.526 §4.5, das offizielle
/// Deygout-Verfahren mit maximal drei Kanten (Hauptkante `vp` ueber den GESAMTEN Pfad, dazu je
/// eine Nebenkante `vt`/`vr` auf der Sender-/Empfaengerseite) plus empirischer Korrektur fuer
/// weitere Gelaenderauheit jenseits dieser drei Kanten:
///
///     L = J(vp) + T * [J(vt) + J(vr) + C]   fuer vp > -0.78, sonst L = 0
///     C = 10.0 + 0.04*D (D = Gesamt-Pfadlaenge in km), T = 1.0 - exp(-J(vp)/6.0)
///
/// Formel/Konstanten gegen den tatsaechlichen ITU-R-P.526-Text verifiziert (siehe
/// radiohorizon.py's eigenes Docstring fuer die Recherche-Quellen), NICHT selbst hergeleitet.
///
/// ERSETZT eine fruehere, unbegrenzt rekursive Variante (jede Gelaendekuppe eine eigene Kante,
/// deren volle Einzeldaempfung aufsummiert), die - wie ihr Python-Gegenstueck vorher auch - bei
/// 3+ signifikanten Kanten bekanntermassen zu pessimistisch war (bestaetigt live: eine reale,
/// manchmal funktionierende ~57-km-Strecke mit rund zehn Gelaendekuppen wurde als 0 % /
/// unmoeglich berechnet). Nur lokale Gelaendekuppen (crest_indices) sind je Kandidat fuer
/// irgendeine der drei Kanten - jeden Punkt der glatten effektiven Erdkruemmungswoelbung als
/// eigene Kante zu behandeln wuerde Verlust allein aus der DEM-Abtastdichte erzeugen.
fn deygout_diffraction_loss_db(distances_m: &[f64], effective_heights_m: &[f64], wavelength_m: f64) -> Result<f64> {
    ensure!(
        distances_m.len() == effective_heights_m.len() && distances_m.len() >= 2,
        "Diffraction profile needs matching distance and height samples"
    );
    ensure!(wavelength_m > 0.0, "Diffraction wavelength and sample spacing must be positive");
    for index in 1..distances_m.len() {
        ensure!(
            distances_m[index] > distances_m[index - 1],
            "Diffraction wavelength and sample spacing must be positive"
        );
    }
    let full_path_length = distances_m[distances_m.len() - 1] - distances_m[0];
    let n = distances_m.len();
    let mut excess_heights = vec![0.0_f64; n];
    for index in 0..n {
        excess_heights[index] = effective_heights_m[index] - effective_heights_m[0]
            - (effective_heights_m[n - 1] - effective_heights_m[0])
                * (distances_m[index] - distances_m[0])
                / full_path_length;
    }
    let mut crest_indices = vec![0usize];
    for index in 1..(n - 1) {
        if excess_heights[index] > excess_heights[index - 1] && excess_heights[index] >= excess_heights[index + 1] {
            crest_indices.push(index);
        }
    }
    crest_indices.push(n - 1);

    let (principal_v, principal_pos) = best_diffraction_edge(
        &crest_indices,
        0,
        crest_indices.len() - 1,
        distances_m,
        effective_heights_m,
        wavelength_m,
    );
    let Some(principal_pos) = principal_pos else {
        return Ok(0.0);
    };
    if principal_v <= -0.78 {
        return Ok(0.0);
    }

    let (t_v, t_pos) = best_diffraction_edge(
        &crest_indices,
        0,
        principal_pos,
        distances_m,
        effective_heights_m,
        wavelength_m,
    );
    let (r_v, r_pos) = best_diffraction_edge(
        &crest_indices,
        principal_pos,
        crest_indices.len() - 1,
        distances_m,
        effective_heights_m,
        wavelength_m,
    );

    let j_p = knife_edge_loss_db(principal_v);
    let j_t = if t_pos.is_some() { knife_edge_loss_db(t_v) } else { 0.0 };
    let j_r = if r_pos.is_some() { knife_edge_loss_db(r_v) } else { 0.0 };
    let total_distance_km = (distances_m[n - 1] - distances_m[0]) / 1000.0;
    let correction_db = 10.0 + 0.04 * total_distance_km;
    let weight = 1.0 - (-j_p / 6.0_f64).exp();
    Ok(j_p + weight * (j_t + j_r + correction_db))
}

/// Entspricht `radiohorizon.calculate()`, reduziert auf die zwei tatsaechlich gecachten
/// Felder. `point_a`/`point_b` sind (lat, lon, antenna_height_m). `ground_a_m` entspricht
/// Python's `ground_a_m=` (vorab bekannte, exakte Bodenhoehe am Repeater) - `ground_b_m`
/// bleibt wie im Original `None` (per DEM abgefragt).
pub fn path_loss_db(
    point_a: (f64, f64, f64),
    point_b: (f64, f64, f64),
    frequency_mhz: f64,
    dem: &CopernicusDem,
    ground_a_m: f64,
) -> Result<f64> {
    let (lat_a, lon_a, height_a_m) = point_a;
    let (lat_b, lon_b, height_b_m) = point_b;
    let total_distance = distance_m(lat_a, lon_a, lat_b, lon_b);
    ensure!(total_distance >= 1.0, "The two points must be at least one meter apart");
    let distance_km = total_distance / 1000.0;
    let free_space_loss = 32.44 + 20.0 * distance_km.log10() + 20.0 * frequency_mhz.log10();

    let ground_a = mm_to_meters(meters_to_mm(ground_a_m));
    let ground_b_raw = dem
        .elevation(lat_b, lon_b)?
        .with_context(|| format!("No terrain elevation is available near {lat_b:.5}, {lon_b:.5}"))?;
    let ground_b = mm_to_meters(meters_to_mm(ground_b_raw));

    let geometric_horizon_m =
        geometric_radio_horizon_distance_m(ground_a + height_a_m, ground_b + height_b_m);
    if total_distance > geometric_horizon_m {
        // Sentinel path: total_path_loss(200.0) - free_space_loss is stored as
        // diffraction_loss_db, so the cached sum is always exactly 200.0 here - matches
        // Python's beyond_geometric_horizon branch bit-for-bit.
        return Ok(200.0);
    }

    let sample_spacing_m = 100.0_f64;
    let sample_count = ((total_distance / sample_spacing_m).ceil() as i64 + 1).clamp(3, 2001) as usize;
    let antenna_a = ground_a + height_a_m;
    let antenna_b = ground_b + height_b_m;
    let wavelength = LIGHT_SPEED_M_S / (frequency_mhz * 1_000_000.0);
    let effective_radius = EARTH_RADIUS_M * EFFECTIVE_EARTH_RADIUS_FACTOR;

    let mut points = Vec::with_capacity(sample_count);
    for index in 0..sample_count {
        let fraction = index as f64 / (sample_count - 1) as f64;
        let lat = lat_a + (lat_b - lat_a) * fraction;
        let lon = lon_a + (lon_b - lon_a) * fraction;
        points.push((lat, lon));
    }
    let mut grounds: Vec<f64> = dem
        .elevation_profile(&points)?
        .into_iter()
        .enumerate()
        .map(|(index, value)| {
            value.with_context(|| {
                format!("No terrain elevation is available near {:.5}, {:.5}", points[index].0, points[index].1)
            })
        })
        .collect::<Result<_>>()?;
    // A canonicalized H3 endpoint may deliberately use ground sampled at an exact external
    // location (the real repeater coordinates) - keep that exact endpoint height, matching
    // Python's calculate().
    let last = grounds.len() - 1;
    grounds[0] = ground_a;
    grounds[last] = ground_b;

    let mut distances = Vec::with_capacity(sample_count);
    let mut obstruction_heights = Vec::with_capacity(sample_count);
    for index in 0..sample_count {
        let fraction = index as f64 / (sample_count - 1) as f64;
        let d1 = total_distance * fraction;
        let d2 = total_distance - d1;
        let earth_bulge = d1 * d2 / (2.0 * effective_radius);
        distances.push(d1);
        obstruction_heights.push(grounds[index] + earth_bulge);
    }

    let mut effective_heights = Vec::with_capacity(sample_count);
    effective_heights.push(antenna_a);
    effective_heights.extend_from_slice(&obstruction_heights[1..last]);
    effective_heights.push(antenna_b);

    let diffraction_loss = deygout_diffraction_loss_db(&distances, &effective_heights, wavelength)?;
    Ok(free_space_loss + diffraction_loss)
}

#[cfg(test)]
mod tests {
    use super::*;
    use copernicus_dem::CopernicusDemConfig;

    /// Cross-checked against Python: `radiohorizon.calculate()` for the identical two
    /// points/frequency (real Copernicus DEM data downloaded fresh, not mocked) returned
    /// `free_space_loss_db=91.99589772540867`, `diffraction_loss_db=18.722207812833467`,
    /// sum `110.71810553824213`. Network access required (downloads real DEM tiles).
    ///
    /// Re-verified (and this expected value updated) when `deygout_diffraction_loss_db()`
    /// changed from an unbounded recursive knife-edge sum to the official ITU-R P.526
    /// three-edge Deygout method with its own empirical correction - ported here 1:1 from
    /// the same change in `python/radiohorizon.py`'s own `_deygout_diffraction_loss_db()`
    /// (see its docstring). The two are meant to always agree exactly (DECISIONS.md #230) -
    /// this test is what catches the two silently drifting apart again.
    #[test]
    fn matches_python_reference_path_loss() {
        let dem = CopernicusDem::new(CopernicusDemConfig {
            cache_dir: std::path::PathBuf::from("cache/copernicus_dem_test"),
            ..CopernicusDemConfig::default()
        })
        .unwrap();
        let ground_a = dem.elevation(52.5, 13.4).unwrap().unwrap();
        let loss = path_loss_db((52.5, 13.4, 20.0), (52.55, 13.45, 10.0), 146.0, &dem, ground_a).unwrap();
        assert!(
            (loss - 110.71810553824213).abs() < 1e-6,
            "expected ~110.71810553824213, got {loss}"
        );
    }
}

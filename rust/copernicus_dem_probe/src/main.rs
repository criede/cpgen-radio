//! Machbarkeitsprobe: kann Rust (ohne GDAL) ein Copernicus-DEM-GLO-30-COG-Tile lesen -
//! insbesondere den "floating point predictor" (TIFF predictor 3), an dem `tifffile`
//! (Python) ohne die kompilierte `imagecodecs`-Abhaengigkeit scheitert? Ergebnis: ja - der
//! reine `tiff`-Crate dekodiert Predictor 3 nativ, siehe ../copernicus_dem (die eigentliche
//! Implementierung, die auch `radiohorizon_precompute` verwendet - dies ist nur noch ein
//! duenner CLI-Demonstrator obendrauf).
//!
//! Usage: cargo run -- <lat> <lon>  (z.B. `cargo run -- 52.5 13.4` fuer Berlin)

use anyhow::{bail, Context, Result};
use copernicus_dem::{CopernicusDem, CopernicusDemConfig};

fn main() -> Result<()> {
    let args: Vec<String> = std::env::args().collect();
    let (lat, lon) = match args.as_slice() {
        [_, lat, lon] => (
            lat.parse::<f64>().context("lat is not a number")?,
            lon.parse::<f64>().context("lon is not a number")?,
        ),
        _ => bail!("usage: copernicus_dem_probe <lat> <lon>"),
    };

    let dem = CopernicusDem::new(CopernicusDemConfig::default())?;
    match dem.elevation(lat, lon)? {
        Some(value) => println!("elevation({lat}, {lon}) = {value:.2} m (EGM2008)"),
        None => println!("elevation({lat}, {lon}) = None (keine Copernicus-DEM-Abdeckung)"),
    }
    Ok(())
}

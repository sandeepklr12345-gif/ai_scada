//! The hot path of `scripts/simulator/thermodynamics.py`, in Rust.
//!
//! A port of the iapws 1.5.5 code the simulator calls every second: IF97 regions 1 and 2, the region 2 backward
//! T(p, h), the saturation line, the B23 boundary, region selection, the saturation-table interpolation, the drum
//! energy and its scipy-style Brent inversion, and the wet-exhaust lever rule. Each step follows the Python's order
//! of operations (including numpy's pairwise sum) so results agree to rounding. Anything outside regions 1, 2 and the
//! wet dome returns `None`, and the Python falls back to iapws exactly as before.

use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use std::sync::OnceLock;

mod coeffs;
use coeffs::*;

// ---- numpy's float64 sum (pairwise, 8 accumulators for 8..=128 items), so sums round the same way

fn np_sum(a: &[f64]) -> f64 {
    let n = a.len();
    if n < 8 {
        let mut res = 0.0;
        for &x in a {
            res += x;
        }
        return res;
    }
    if n <= 128 {
        let mut r = [a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]];
        let mut i = 8;
        while i < n - (n % 8) {
            for k in 0..8 {
                r[k] += a[i + k];
            }
            i += 8;
        }
        let mut res = ((r[0] + r[1]) + (r[2] + r[3])) + ((r[4] + r[5]) + (r[6] + r[7]));
        while i < n {
            res += a[i];
            i += 1;
        }
        return res;
    }
    let half = (n / 2) - (n / 2) % 8;
    np_sum(&a[..half]) + np_sum(&a[half..])
}

fn sum_terms<const N: usize>(f: impl Fn(usize) -> f64) -> f64 {
    let mut t = [0.0f64; N];
    for (k, v) in t.iter_mut().enumerate() {
        *v = f(k);
    }
    np_sum(&t)
}

// ---- saturation line and region boundaries (iapws97 _PSat_T, _TSat_P, _t_P, _Bound_TP)

const NSAT: [f64; 11] = [0.0, 0.11670521452767E+04, -0.72421316703206E+06, -0.17073846940092E+02, 0.12020824702470E+05,
    -0.32325550322333E+07, 0.14915108613530E+02, -0.48232657361591E+04, 0.40511340542057E+06, -0.23855557567849E+00,
    0.65017534844798E+03];

fn psat_t(t: f64) -> Option<f64> {
    if t < 273.15 || t > TC {
        return None;
    }
    let n = &NSAT;
    let tita = t + n[9] / (t - n[10]);
    let a = tita.powf(2.0) + n[1] * tita + n[2];
    let b = n[3] * tita.powf(2.0) + n[4] * tita + n[5];
    let c = n[6] * tita.powf(2.0) + n[7] * tita + n[8];
    Some((2.0 * c / (-b + (b.powf(2.0) - 4.0 * a * c).powf(0.5))).powf(4.0))
}

fn tsat_p(p: f64) -> Option<f64> {
    if p < 611.212677 / 1e6 || p > 22.064 {
        return None;
    }
    let n = &NSAT;
    let beta = p.powf(0.25);
    let e = beta.powf(2.0) + n[3] * beta + n[6];
    let f = n[1] * beta.powf(2.0) + n[4] * beta + n[7];
    let g = n[2] * beta.powf(2.0) + n[5] * beta + n[8];
    let d = 2.0 * g / (-f - (f.powf(2.0) - 4.0 * e * g).powf(0.5));
    Some((n[10] + d - ((n[10] + d).powf(2.0) - 4.0 * (n[9] + n[10] * d)).powf(0.5)) / 2.0)
}

fn t_b23(p: f64) -> f64 {
    let n = [0.10192970039326e-2, 0.57254459862746e3, 0.1391883977870e2];
    n[1] + ((p - n[2]) / n[0]).powf(0.5)
}

/// IF97 region for (T K, P MPa); 0 where iapws gives None or would raise.
fn bound_tp(t: f64, p: f64) -> u8 {
    if 1073.15 < t && t <= 2273.15 && PMIN <= p && p <= 50.0 {
        5
    } else if PMIN <= p && p <= PS_623 {
        match tsat_p(p) {
            Some(ts) if 273.15 <= t && t <= ts => 1,
            Some(ts) if ts < t && t <= 1073.15 => 2,
            _ => 0,
        }
    } else if PS_623 < p && p <= 100.0 {
        let tb = t_b23(p);
        if 273.15 <= t && t <= 623.15 {
            1
        } else if 623.15 < t && t < tb {
            3
        } else if tb <= t && t <= 1073.15 {
            2
        } else {
            0
        }
    } else {
        0
    }
}

// ---- regions 1 and 2: h, s, v, cp (iapws97 _Region1, _Region2, Region2_cp0)

#[derive(Clone, Copy)]
struct Props {
    h: f64,
    s: f64,
    v: f64,
    cp: f64,
}

fn region1(t: f64, p: f64) -> Props {
    let tr = 1386.0 / t;
    let pr = p / 16.53;
    let (a, b) = (7.1 - pr, tr - 1.222);
    let (n, li, lj) = (&REGION1_N, &REGION1_LI, &REGION1_LJ);
    let g = sum_terms::<34>(|k| n[k] * a.powf(li[k]) * b.powf(lj[k]));
    let gp = -sum_terms::<34>(|k| n[k] * li[k] * a.powf(li[k] - 1.0) * b.powf(lj[k]));
    let gt = sum_terms::<34>(|k| n[k] * lj[k] * a.powf(li[k]) * b.powf(lj[k] - 1.0));
    let gtt = sum_terms::<34>(|k| n[k] * lj[k] * (lj[k] - 1.0) * a.powf(li[k]) * b.powf(lj[k] - 2.0));
    Props {
        v: pr * gp * R * t / p / 1000.0,
        h: tr * gt * R * t,
        s: R * (tr * gt - g),
        cp: -R * tr.powf(2.0) * gtt,
    }
}

fn region2(t: f64, p: f64) -> Props {
    let tr = 540.0 / t;
    let pr = p / 1.0;
    let (no, jo) = (&REGION2_CP0_NO, &REGION2_CP0_JO);
    let go = pr.ln() + sum_terms::<9>(|k| no[k] * tr.powf(jo[k]));
    let gop = pr.powf(-1.0);
    let got = sum_terms::<9>(|k| no[k] * jo[k] * tr.powf(jo[k] - 1.0));
    let gott = sum_terms::<9>(|k| no[k] * jo[k] * (jo[k] - 1.0) * tr.powf(jo[k] - 2.0));
    let b = tr - 0.5;
    let (n, li, lj) = (&REGION2_N, &REGION2_LI, &REGION2_LJ);
    let gr = sum_terms::<43>(|k| n[k] * pr.powf(li[k]) * b.powf(lj[k]));
    let grp = sum_terms::<43>(|k| n[k] * li[k] * pr.powf(li[k] - 1.0) * b.powf(lj[k]));
    let grt = sum_terms::<43>(|k| n[k] * lj[k] * pr.powf(li[k]) * b.powf(lj[k] - 1.0));
    let grtt = sum_terms::<43>(|k| n[k] * lj[k] * (lj[k] - 1.0) * pr.powf(li[k]) * b.powf(lj[k] - 2.0));
    Props {
        v: pr * (gop + grp) * R * t / p / 1000.0,
        h: tr * (got + grt) * R * t,
        s: R * (tr * (got + grt) - (go + gr)),
        cp: -R * tr.powf(2.0) * (gott + grtt),
    }
}

// ---- region 2 backward T(p, h) (iapws97 _Backward2_T_Ph and its three sub-regions)

fn backward2_t_ph(p: f64, h: f64) -> f64 {
    let nu = h / 2000.0;
    let sub = |n: &[f64], li: &[f64], lj: &[f64], pr: f64, x: f64| -> f64 {
        let terms: Vec<f64> = (0..n.len()).map(|k| n[k] * pr.powf(li[k]) * x.powf(lj[k])).collect();
        np_sum(&terms)
    };
    let a = || sub(&BACKWARD2A_T_PH_N, &BACKWARD2A_T_PH_LI, &BACKWARD2A_T_PH_LJ, p / 1.0, nu - 2.1);
    let b = || sub(&BACKWARD2B_T_PH_N, &BACKWARD2B_T_PH_LI, &BACKWARD2B_T_PH_LJ, p / 1.0 - 2.0, nu - 2.6);
    let c = || sub(&BACKWARD2C_T_PH_N, &BACKWARD2C_T_PH_LI, &BACKWARD2C_T_PH_LJ, p / 1.0 + 25.0, nu - 1.8);
    let mut t = if p <= 4.0 {
        a()
    } else if p <= 6.546699678 {
        b()
    } else {
        let hbc = 0.26526571908428e4 + ((p - 4.5257578905948) / 1.2809002730136e-4).powf(0.5);
        if h >= hbc { b() } else { c() }
    };
    if p <= 22.064 {
        if let Some(ts) = tsat_p(p) {
            t = if t > ts { t } else { ts };
        }
    }
    t
}

// ---- the saturation table thermodynamics.py builds from iapws, handed over once

struct Sat {
    grid0: f64,
    step: f64,
    rows: Vec<[f64; 9]>,
}

static SAT: OnceLock<Sat> = OnceLock::new();

fn sat_row(p: f64) -> PyResult<[f64; 9]> {
    let sat = SAT.get().ok_or_else(|| PyRuntimeError::new_err("saturation table not loaded"))?;
    let position = (p.ln() - sat.grid0) / sat.step;
    let last = sat.rows.len() as i64 - 2;
    let i = (position as i64).max(0).min(last);
    let fraction = position - i as f64;
    let (lo, hi) = (&sat.rows[i as usize], &sat.rows[i as usize + 1]);
    let mut out = [0.0; 9];
    for k in 0..9 {
        out[k] = lo[k] + fraction * (hi[k] - lo[k]);
    }
    Ok(out)
}

// ---- functions Python calls

/// Load the saturation table: first log-pressure, its step, and the rows (T, hf, hg, uf, ug, vf, vg, sf, sg).
#[pyfunction]
fn set_saturation(grid0: f64, step: f64, rows: Vec<[f64; 9]>) {
    let _ = SAT.set(Sat { grid0, step, rows });
}

#[pyfunction]
fn saturated(p: f64) -> PyResult<[f64; 9]> {
    sat_row(p)
}

#[pyfunction]
fn region(t: f64, p: f64) -> u8 {
    bound_tp(t, p)
}

/// (h, s, v, cp, x, region) for regions 1 and 2; None means "use iapws".
#[pyfunction]
fn state_pt(p: f64, celsius: f64) -> Option<(f64, f64, f64, f64, u8, u8)> {
    let t = celsius + 273.15;
    match bound_tp(t, p) {
        1 => {
            let r = region1(t, p);
            Some((r.h, r.s, r.v, r.cp, 0, 1))
        }
        2 => {
            let r = region2(t, p);
            Some((r.h, r.s, r.v, r.cp, 1, 2))
        }
        _ => None,
    }
}

/// (0, T, h, x, s) inside the dome; (1, celsius) when the state is superheated region 2 (Python then calls state_pt);
/// None means "use iapws".
#[pyfunction]
fn state_ph(p: f64, h: f64) -> PyResult<Option<(u8, f64, f64, f64, f64)>> {
    let sat = sat_row(p)?;
    if sat[1] <= h && h <= sat[2] {
        let quality = (h - sat[1]) / (sat[2] - sat[1]);
        return Ok(Some((0, sat[0], h, quality, sat[7] + quality * (sat[8] - sat[7]))));
    }
    if h > sat[2] {
        let mut t = backward2_t_ph(p, h);
        if bound_tp(t, p) == 2 {
            for _ in 0..2 {
                let r = region2(t, p);
                t += (h - r.h) / r.cp;
            }
            return Ok(Some((1, t - 273.15, 0.0, 0.0, 0.0)));
        }
    }
    Ok(None)
}

/// (h_in, h_out, work) for a dry-steam inlet expanding into the wet dome; None means "use iapws".
#[pyfunction]
fn expansion_wet(outlet_p: f64, h: f64, s: f64, efficiency: f64) -> PyResult<Option<(f64, f64, f64)>> {
    let sat = sat_row(outlet_p)?;
    let (hf, hg, sf, sg) = (sat[1], sat[2], sat[7], sat[8]);
    if !(sf <= s && s <= sg) {
        return Ok(None);
    }
    let hs = hf + (s - sf) / (sg - sf) * (hg - hf);
    let x = efficiency * (h - hs);
    let work = if x > 0.0 { x } else { 0.0 };
    Ok(Some((h, h - work, work)))
}

fn drum_energy_of(p: f64, mass: f64, volume: f64, wall: f64) -> PyResult<f64> {
    let s = sat_row(p)?;
    let (t, uf, ug, vf, vg) = (s[0], s[3], s[4], s[5], s[6]);
    let vapour = (volume - mass * vf) / (vg - vf);
    Ok(mass * uf + vapour * (ug - uf) + wall * (t - 273.15))
}

#[pyfunction]
fn drum_energy(p: f64, mass: f64, volume: f64, wall: f64) -> PyResult<f64> {
    drum_energy_of(p, mass, volume, wall)
}

/// scipy.optimize.brentq (its C code, step for step), xtol 1e-10, rtol 4 eps, 100 iterations.
fn brentq(f: impl Fn(f64) -> PyResult<f64>, xa: f64, xb: f64, xtol: f64) -> PyResult<Option<f64>> {
    let rtol = 4.0 * f64::EPSILON;
    let (mut xpre, mut xcur) = (xa, xb);
    let (mut xblk, mut fblk, mut spre, mut scur) = (0.0f64, 0.0f64, 0.0f64, 0.0f64);
    let mut fpre = f(xpre)?;
    let mut fcur = f(xcur)?;
    if fpre == 0.0 {
        return Ok(Some(xpre));
    }
    if fcur == 0.0 {
        return Ok(Some(xcur));
    }
    if fpre.is_sign_negative() == fcur.is_sign_negative() {
        return Ok(None);
    }
    for _ in 0..100 {
        if fpre != 0.0 && fcur != 0.0 && fpre.is_sign_negative() != fcur.is_sign_negative() {
            xblk = xpre;
            fblk = fpre;
            scur = xcur - xpre;
            spre = scur;
        }
        if fblk.abs() < fcur.abs() {
            xpre = xcur;
            xcur = xblk;
            xblk = xpre;
            fpre = fcur;
            fcur = fblk;
            fblk = fpre;
        }
        let delta = (xtol + rtol * xcur.abs()) / 2.0;
        let sbis = (xblk - xcur) / 2.0;
        if fcur == 0.0 || sbis.abs() < delta {
            return Ok(Some(xcur));
        }
        if spre.abs() > delta && fcur.abs() < fpre.abs() {
            let stry = if xpre == xblk {
                -fcur * (xcur - xpre) / (fcur - fpre)
            } else {
                let dpre = (fpre - fcur) / (xpre - xcur);
                let dblk = (fblk - fcur) / (xblk - xcur);
                -fcur * (fblk * dblk - fpre * dpre) / (dblk * dpre * (fblk - fpre))
            };
            if 2.0 * stry.abs() < spre.abs().min(3.0 * sbis.abs() - delta) {
                spre = scur;
                scur = stry;
            } else {
                spre = sbis;
                scur = sbis;
            }
        } else {
            spre = sbis;
            scur = sbis;
        }
        xpre = xcur;
        fpre = fcur;
        if scur.abs() > delta {
            xcur += scur;
        } else {
            xcur += if sbis > 0.0 { delta } else { -delta };
        }
        fcur = f(xcur)?;
    }
    Err(PyRuntimeError::new_err(format!("Failed to converge after 100 iterations, value is {xcur}")))
}

/// Drum pressure from stored energy; ValueError with thermodynamics.py's messages.
#[pyfunction]
fn drum_pressure(energy: f64, mass: f64, volume: f64, wall: f64, min_p: f64, max_p: f64) -> PyResult<f64> {
    let p = brentq(|p| Ok(drum_energy_of(p, mass, volume, wall)? - energy), min_p, max_p, 1e-10)?
        .ok_or_else(|| PyValueError::new_err("Drum energy outside supported subcritical IF97 envelope"))?;
    let s = sat_row(p)?;
    let vapour = (volume - mass * s[5]) / (s[6] - s[5]);
    if !(0.0 <= vapour && vapour <= mass) {
        return Err(PyValueError::new_err("Drum is no longer two phase; flooded/dry-vessel model required"));
    }
    Ok(p)
}

#[pyfunction]
fn saturation_kpa(celsius: f64) -> Option<f64> {
    psat_t(celsius + 273.15).map(|p| p * 1000.0)
}

#[pyfunction]
fn boiling_c(kpa: f64) -> Option<f64> {
    tsat_p(kpa / 1000.0).map(|t| t - 273.15)
}

#[pymodule]
fn ai_scada_steam(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(set_saturation, m)?)?;
    m.add_function(wrap_pyfunction!(saturated, m)?)?;
    m.add_function(wrap_pyfunction!(region, m)?)?;
    m.add_function(wrap_pyfunction!(state_pt, m)?)?;
    m.add_function(wrap_pyfunction!(state_ph, m)?)?;
    m.add_function(wrap_pyfunction!(expansion_wet, m)?)?;
    m.add_function(wrap_pyfunction!(drum_energy, m)?)?;
    m.add_function(wrap_pyfunction!(drum_pressure, m)?)?;
    m.add_function(wrap_pyfunction!(saturation_kpa, m)?)?;
    m.add_function(wrap_pyfunction!(boiling_c, m)?)?;
    Ok(())
}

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

/// x ** (e[k] - shift) for every k; shift 0.0 computes x.powf(e[k] - 0.0), which is x.powf(e[k]) exactly.
fn powers<const N: usize>(x: f64, e: &[f64], shift: f64) -> [f64; N] {
    let mut out = [0.0f64; N];
    for (k, v) in out.iter_mut().enumerate() {
        *v = if shift == 0.0 { x.powf(e[k]) } else { x.powf(e[k] - shift) };
    }
    out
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
    // Each distinct power once: the same powf call gives the same bits, so the sums round exactly as before.
    let (ai, ai1) = (powers::<34>(a, li, 0.0), powers::<34>(a, li, 1.0));
    let (bj, bj1, bj2) = (powers::<34>(b, lj, 0.0), powers::<34>(b, lj, 1.0), powers::<34>(b, lj, 2.0));
    let g = sum_terms::<34>(|k| n[k] * ai[k] * bj[k]);
    let gp = -sum_terms::<34>(|k| n[k] * li[k] * ai1[k] * bj[k]);
    let gt = sum_terms::<34>(|k| n[k] * lj[k] * ai[k] * bj1[k]);
    let gtt = sum_terms::<34>(|k| n[k] * lj[k] * (lj[k] - 1.0) * ai[k] * bj2[k]);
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
    let (pi, pi1) = (powers::<43>(pr, li, 0.0), powers::<43>(pr, li, 1.0));
    let (bj, bj1, bj2) = (powers::<43>(b, lj, 0.0), powers::<43>(b, lj, 1.0), powers::<43>(b, lj, 2.0));
    let gr = sum_terms::<43>(|k| n[k] * pi[k] * bj[k]);
    let grp = sum_terms::<43>(|k| n[k] * li[k] * pi1[k] * bj[k]);
    let grt = sum_terms::<43>(|k| n[k] * lj[k] * pi[k] * bj1[k]);
    let grtt = sum_terms::<43>(|k| n[k] * lj[k] * (lj[k] - 1.0) * pi[k] * bj2[k]);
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

// ---- the plant model (scripts/simulator/plant.py) on top of the functions above
//
// Each helper returns None exactly where the Python would raise or hand over to iapws; the caller then returns None
// and Python runs its own code on the unchanged state, so errors and fallbacks stay as they were. The arithmetic
// follows plant.py's order of operations, and Python's min/max are copied (they keep the first argument on a tie).

const MIN_P: f64 = 0.000612;
const MAX_P: f64 = 21.0;
const COAL_MAX: f64 = 360.0;
const AIR_MAX: f64 = 560.0;
const STEAM_VALVE: f64 = 115.0;
const FEED_MAX: f64 = 2200.0;
const SPRAY_MAX: f64 = 500.0;
const RATED_MW: f64 = 600.0;

fn pmax(a: f64, b: f64) -> f64 {
    if b > a { b } else { a }
}

fn pmin(a: f64, b: f64) -> f64 {
    if b < a { b } else { a }
}

fn kg_s(t_h: f64) -> f64 {
    t_h / 3.6
}

fn in_p(p: f64) -> bool {
    p.is_finite() && MIN_P <= p && p <= MAX_P
}

// thermodynamics.py keeps state_pt and state_ph in an lru_cache, and the engine asks for the same states many times a
// second (each control loop, then the plant step). A small direct-mapped cache keyed on the exact bits does the same
// job here; a hit returns the value computed before, so results do not change.

const CACHE_SLOTS: usize = 512;

type PtValue = Option<(Props, f64)>;
type PhValue = Option<(f64, f64, f64, f64)>;

thread_local! {
    static PT_CACHE: std::cell::RefCell<Vec<Option<((u64, u64), PtValue)>>> = std::cell::RefCell::new(vec![None; CACHE_SLOTS]);
    static PH_CACHE: std::cell::RefCell<Vec<Option<((u64, u64), PhValue)>>> = std::cell::RefCell::new(vec![None; CACHE_SLOTS]);
}

fn slot(key: (u64, u64)) -> usize {
    let mixed = key.0.wrapping_mul(0x9E37_79B9_7F4A_7C15) ^ key.1.wrapping_mul(0xC2B2_AE3D_27D4_EB4F);
    (mixed >> 32) as usize % CACHE_SLOTS
}

/// thermodynamics.state_pt: (props, x) for regions 1 and 2.
fn st_pt(p: f64, celsius: f64) -> PtValue {
    let key = (p.to_bits(), celsius.to_bits());
    let i = slot(key);
    if let Some(hit) = PT_CACHE.with(|c| c.borrow()[i].filter(|(k, _)| *k == key).map(|(_, v)| v)) {
        return hit;
    }
    let value = st_pt_uncached(p, celsius);
    PT_CACHE.with(|c| c.borrow_mut()[i] = Some((key, value)));
    value
}

fn st_pt_uncached(p: f64, celsius: f64) -> PtValue {
    if !(in_p(p) && celsius.is_finite() && 0.01 <= celsius && celsius <= 800.0) {
        return None;
    }
    let t = celsius + 273.15;
    match bound_tp(t, p) {
        1 => Some((region1(t, p), 0.0)),
        2 => Some((region2(t, p), 1.0)),
        _ => None,
    }
}

/// thermodynamics.state_ph: (T K, h, x, s).
fn st_ph(p: f64, h: f64) -> PhValue {
    let key = (p.to_bits(), h.to_bits());
    let i = slot(key);
    if let Some(hit) = PH_CACHE.with(|c| c.borrow()[i].filter(|(k, _)| *k == key).map(|(_, v)| v)) {
        return hit;
    }
    let value = st_ph_uncached(p, h);
    PH_CACHE.with(|c| c.borrow_mut()[i] = Some((key, value)));
    value
}

fn st_ph_uncached(p: f64, h: f64) -> PhValue {
    if !(in_p(p) && h.is_finite()) {
        return None;
    }
    let sat = sat_row(p).ok()?;
    if sat[1] <= h && h <= sat[2] {
        let quality = (h - sat[1]) / (sat[2] - sat[1]);
        return Some((sat[0], h, quality, sat[7] + quality * (sat[8] - sat[7])));
    }
    if h > sat[2] {
        let mut t = backward2_t_ph(p, h);
        if bound_tp(t, p) == 2 {
            for _ in 0..2 {
                let r = region2(t, p);
                t += (h - r.h) / r.cp;
            }
            let celsius = t - 273.15;
            let (r, x) = st_pt(p, celsius)?;
            return Some((celsius + 273.15, r.h, x, r.s));
        }
    }
    None
}

fn sat_checked(p: f64) -> Option<[f64; 9]> {
    if !in_p(p) {
        return None;
    }
    sat_row(p).ok()
}

fn boiling(kpa: f64) -> Option<f64> {
    if !(kpa.is_finite() && MIN_P * 1000.0 <= kpa && kpa <= MAX_P * 1000.0) {
        return None;
    }
    tsat_p(kpa / 1000.0).map(|t| t - 273.15)
}

fn sat_kpa(celsius: f64) -> Option<f64> {
    if !(celsius.is_finite() && 0.01 <= celsius && celsius < 373.946) {
        return None;
    }
    psat_t(celsius + 273.15).map(|p| p * 1000.0)
}

/// thermodynamics.expansion: (h_in, h_out, work); the inlet is (p, celsius), or (p, h) when an enthalpy is given.
fn expand(p: f64, celsius: f64, condenser_kpa: f64, efficiency: f64, enthalpy: Option<f64>) -> Option<(f64, f64, f64)> {
    let (h, s, x) = match enthalpy {
        None => {
            let (r, x) = st_pt(p, celsius)?;
            (r.h, r.s, x)
        }
        Some(e) => {
            let (_, h, x, s) = st_ph(p, e)?;
            (h, s, x)
        }
    };
    let outlet_p = condenser_kpa / 1000.0;
    if !(MIN_P <= outlet_p && outlet_p <= MAX_P) || !(0.0 < efficiency && efficiency <= 1.0) {
        return None;
    }
    if x != 1.0 || outlet_p >= p {
        return Some((h, h, 0.0));
    }
    let sat = sat_row(outlet_p).ok()?;
    let (hf, hg, sf, sg) = (sat[1], sat[2], sat[7], sat[8]);
    if !(sf <= s && s <= sg) {
        return None;
    }
    let hs = hf + (s - sf) / (sg - sf) * (hg - hf);
    let work = pmax(0.0, efficiency * (h - hs));
    Some((h, h - work, work))
}

fn feed_h(p: f64, feedwater_c: f64) -> Option<f64> {
    let b = boiling(p * 1000.0)?;
    Some(st_pt(p, pmin(feedwater_c, b - 5.0))?.0.h)
}

fn drum_p(energy: f64, mass: f64, volume: f64, wall: f64) -> Option<f64> {
    if ![energy, mass, volume, wall].iter().all(|v| v.is_finite() && *v > 0.0) {
        return None;
    }
    drum_pressure(energy, mass, volume, wall, MIN_P, MAX_P).ok()
}

fn oxygen_of(coal: f64, air: f64) -> f64 {
    if coal < 5.0 {
        return 20.9;
    }
    pmin(20.9, pmax(0.0, 21.0 * (1.0 - coal / pmax(air, 1.0))))
}

fn oxygen_curve(power: f64) -> f64 {
    pmin(8.2, pmax(3.6, 13.35 - 0.0167 * power))
}

/// plant.steam_for with the pressure already chosen: t/h of steam for a power.
#[pyfunction]
fn steam_for(power: f64, p: f64, celsius: f64, condenser: f64, turbine_eta: f64, generator_eta: f64, wear: f64) -> Option<f64> {
    if power <= 0.0 {
        return Some(0.0);
    }
    let work = expand(p, celsius, condenser, turbine_eta * (1.0 - 0.04 * wear), None)?.2;
    Some(if work > 0.0 { power * 1000.0 / (generator_eta * work) * 3.6 } else { 0.0 })
}

/// plant.coal_for: t/h of coal for a steam flow.
#[pyfunction]
fn coal_for(steam: f64, p: f64, celsius: f64, feedwater_c: f64, boiler_eta: f64, lhv: f64) -> Option<f64> {
    let dh = st_pt(p, celsius)?.0.h - feed_h(p, feedwater_c)?;
    Some(pmax(0.0, steam) * pmax(0.0, dh) / (boiler_eta * lhv))
}

/// plant.spray_for: t/h of spray that brings dry steam down to a temperature.
#[pyfunction]
fn spray_for(steam: f64, p: f64, celsius: f64, free_steam_c: f64, feedwater_c: f64) -> Option<f64> {
    let hot = st_pt(p, free_steam_c)?.0.h;
    let target = st_pt(p, celsius)?.0.h;
    let cold = feed_h(p, feedwater_c)?;
    if hot - cold == 0.0 {
        return None;
    }
    Some(pmax(0.0, steam * (hot - target) / (hot - cold)))
}

/// thermodynamics.pump_current for a positive flow; cfg is (suction MPa, suction C, margin MPa, pump eta, volts,
/// power factor, motor eta).
#[pyfunction]
fn pump_current(flow_th: f64, p: f64, cfg: [f64; 7], wear: f64) -> Option<f64> {
    let [suction_p, suction_c, margin, pump_eta, volts, pf, motor_eta] = cfg;
    let (suction, x) = st_pt(suction_p, suction_c)?;
    if x != 0.0 {
        return None;
    }
    let rho = 1.0 / suction.v;
    let delta_pa = pmax(0.0, (p + margin - suction_p) * 1e6);
    let head_m = delta_pa / (rho * 9.80665);
    let volume_flow = kg_s(flow_th) / rho;
    let eta = pump_eta * (1.0 - 0.2 * wear);
    let shaft_w = rho * 9.80665 * volume_flow * head_m / eta;
    Some(shaft_w / (3.0f64.sqrt() * volts * pf * motor_eta))
}

/// One step of plant.Plant.advance. state is plant.FAST_STATE, valves (coal, damper, feedwater, spray, governor,
/// cooling), effects (leak, fouling, turbine, generator, pump, mill, mill_blockage), cfg plant.FAST_CFG. Returns the
/// new state with exhaust_h added and the balance in plant.FAST_BALANCE order, or None for the Python path.
#[pyfunction]
#[pyo3(signature = (state, breaker, latched, fuel, valves, effects, dt, clock_s, cfg))]
fn plant_advance(state: [f64; 31], breaker: bool, latched: bool, fuel: bool, valves: [f64; 6], effects: [f64; 7], dt: f64,
                 clock_s: f64, cfg: [f64; 21]) -> Option<(Vec<f64>, [f64; 12])> {
    let [mut pressure, mut pressure_rate, _steam_temperature, mut free_temperature, _steam, mut spray, mut feed,
         mut coal, mut heat, mut air, mut mass, mut drum_u, mut superheater_u, mut level_mass, _swell, _evaporation,
         _bypass, _relief, _blowdown, _overflow, _leak, mut cooling, mut cw_in, _cw_out, condenser_pressure_in,
         mut condenser_temperature, mut speed, mut power, _electrical, mut bearing, mut winding] = state;
    let [v_coal, v_damper, v_feed, v_spray, v_governor, v_cooling] = valves;
    let [e_leak, e_fouling, e_turbine, e_generator, e_pump, e_mill, e_blockage] = effects;
    let [feedwater_c, free_steam_c, boiler_eta, lhv, max_spray_fraction, min_inventory, sh_capacity, boiler_loss, ambient_c,
         drum_volume, overflow_fraction, drum_wall, initial_mass, kg_per_mm, turbine_eta, generator_eta, cooling_flow,
         cooling_density, cooling_cp, condenser_ua, condenser_capacity] = cfg;
    let mut condenser_pressure = condenser_pressure_in;

    let before_m = mass;
    let before_u = drum_u + superheater_u;
    let old_pressure = pressure;
    let sat = sat_checked(pressure)?;
    let (ts, hf, hg) = (sat[0] - 273.15, sat[1], sat[2]);
    let fw = feed_h(pressure, feedwater_c)?;
    let mill_limit = pmax(0.0, 1.0 - 0.15 * e_mill - e_blockage);
    let command = if fuel { v_coal / 100.0 * COAL_MAX * mill_limit } else { 0.0 };
    coal += (command - coal) * dt / (if fuel { 40.0 } else { 8.0 });
    air += (v_damper / 100.0 * AIR_MAX - air) * dt / 15.0;
    let oxygen = oxygen_of(coal, air);
    let burn = pmin(1.0, pmax(0.0, oxygen / 1.5));
    let excess = pmax(0.0, 1.0 - 0.006 * pmax(0.0, oxygen - oxygen_curve(power)));
    let q_scale = boiler_eta * lhv / 3.6;
    let q = heat * q_scale;
    heat += (coal * burn * excess - heat) * dt / 30.0;
    feed += (v_feed / 100.0 * FEED_MAX * (1.0 - 0.25 * e_pump) - feed) * dt / 6.0;
    spray += (v_spray / 100.0 * SPRAY_MAX - spray) * dt / 8.0;
    let mut turbine = if latched { STEAM_VALVE * v_governor / 100.0 * pressure } else { 0.0 };
    let mut bypass = if breaker { 0.0 } else { pmin(900.0, pmax(0.0, pressure - 6.2) * 400.0) };
    let mut relief = pmax(0.0, pressure - 18.8) * 3000.0;
    let mut leak = pmax(0.0, e_leak);
    let mut out = turbine + bypass + relief + leak;
    spray = pmin(spray, max_spray_fraction * out);
    let drum_out = pmax(0.0, out - spray);
    let available = pmax(0.0, mass - min_inventory) / dt + kg_s(feed);
    let scale = pmin(1.0, available / pmax(kg_s(drum_out), 1e-12));
    turbine *= scale;
    bypass *= scale;
    relief *= scale;
    leak *= scale;
    spray *= scale;
    out = turbine + bypass + relief + leak;
    let drum_out = out - spray;
    let steam = turbine;
    let mut blowdown = if level_mass > 100.0 && !breaker { 60.0 } else { 0.0 };
    blowdown = pmin(blowdown, pmax(0.0, (available - kg_s(drum_out)) * 3.6));
    let design_h = st_pt(pressure, free_steam_c)?.0.h;
    if design_h - fw == 0.0 {
        return None;
    }
    let fraction = pmax(0.0, pmin(1.0, (design_h - hg) / (design_h - fw)));
    let mut q_sh = q * fraction;
    let free_h = st_pt(pressure, pmax(ts + 0.01, free_temperature))?.0.h;
    let sh_to_steam = kg_s(drum_out) * (free_h - hg);
    superheater_u += (q_sh - sh_to_steam) * dt;
    free_temperature = superheater_u / sh_capacity;
    if free_temperature < ts + 0.01 {
        let correction = sh_capacity * (ts + 0.01 - free_temperature);
        superheater_u += correction;
        q_sh += correction / dt;
        free_temperature = ts + 0.01;
    }
    let mixed_h;
    let steam_temperature;
    if out > 1e-9 {
        mixed_h = (drum_out * free_h + spray * fw) / out;
        steam_temperature = st_ph(pressure, mixed_h)?.0 - 273.15;
    } else {
        mixed_h = free_h;
        steam_temperature = free_temperature;
    }
    let loss = boiler_loss * pmax(0.0, ts - ambient_c);
    mass += kg_s(feed - drum_out - blowdown) * dt;
    drum_u += (q - q_sh - loss + kg_s(feed) * fw - kg_s(drum_out) * hg - kg_s(blowdown) * hf) * dt;
    let mut overflow = 0.0;
    let max_mass = overflow_fraction * drum_volume / sat[5];
    if mass > max_mass {
        let spill = mass - max_mass;
        mass -= spill;
        drum_u -= spill * hf;
        overflow = spill / dt * 3.6;
    }
    pressure = drum_p(drum_u, mass, drum_volume, drum_wall)?;
    let rate = (pressure - old_pressure) / dt;
    pressure_rate += (rate - pressure_rate) * dt / 10.0;
    level_mass = (mass - initial_mass) / kg_per_mm;
    let swell = -4000.0 * pressure_rate;
    let drain_heat = kg_s(blowdown + overflow) * (hf - fw);
    let evaporation = pmax(0.0, q - loss - drain_heat) / pmax(1.0, mixed_h - fw) * 3.6;
    let mass_net = kg_s(feed + spray - out - blowdown - overflow);
    let energy_net = q - loss + kg_s(feed + spray) * fw - kg_s(out) * mixed_h - kg_s(blowdown + overflow) * hf;
    let mass_in = kg_s(feed + spray);
    let mass_out = kg_s(out + blowdown + overflow);
    let mass_residual = mass - before_m - mass_net * dt;
    let energy_residual = drum_u + superheater_u - before_u - energy_net * dt;
    let furnace_storage = coal * burn * excess * q_scale - q;
    let (hin, hout, work) = expand(old_pressure, steam_temperature, condenser_pressure,
                                   turbine_eta * (1.0 - 0.04 * e_turbine), Some(mixed_h))?;
    let exhaust_h = hout;
    let gross = kg_s(turbine) * work * generator_eta / 1000.0;
    let electrical = if breaker { gross } else { 0.0 };
    let hc = sat_checked(condenser_pressure / 1000.0)?[1];
    let rejected = kg_s(turbine) * (hout - hc) + kg_s(bypass) * (hin - hc);
    let ambient = 18.0 + 3.0 * (2.0 * std::f64::consts::PI * clock_s / 86400.0).sin();
    cw_in += (ambient - cw_in) * dt / 600.0;
    cooling += (v_cooling - cooling) * dt / 10.0;
    let flow = pmax(0.0, cooling / 100.0) * cooling_flow * cooling_density;
    let capacity_flow = flow * cooling_cp;
    let ua = condenser_ua / (1.0 + 3.5 * e_fouling);
    let conductance = if capacity_flow > 1e-9 { capacity_flow * (-(-ua / capacity_flow).exp_m1()) } else { 0.0 };
    let removed = conductance * pmax(0.0, condenser_temperature - cw_in);
    let cw_out = if capacity_flow > 1e-9 { cw_in + removed / capacity_flow } else { cw_in };
    condenser_temperature += (rejected - removed) * dt / condenser_capacity;
    condenser_pressure = sat_kpa(condenser_temperature)?;
    let shaft = kg_s(turbine) * work;
    if breaker {
        power += (gross - power) * dt / 4.0;
        speed += (3000.0 - speed) * dt;
    } else {
        power = 0.0;
        let drag = 3.0 * (speed / 3000.0).powf(2.0) + 0.3;
        speed = pmax(0.0, speed + (gross / RATED_MW * 3000.0 / 14.0 - drag * 0.6) * dt);
    }
    let load = power / RATED_MW;
    bearing += (45.0 + 33.0 * speed / 3000.0 + 8.0 * load + 35.0 * e_turbine - bearing) * dt / 180.0;
    winding += (40.0 + 60.0 * load * load + 12.0 * load + 45.0 * e_generator - winding) * dt / 400.0;

    let new_state = vec![pressure, pressure_rate, steam_temperature, free_temperature, steam, spray, feed, coal, heat, air,
                         mass, drum_u, superheater_u, level_mass, swell, evaporation, bypass, relief, blowdown, overflow,
                         leak, cooling, cw_in, cw_out, condenser_pressure, condenser_temperature, speed, power, electrical,
                         bearing, winding, exhaust_h];
    let balance = [mass_in, mass_out, mass_residual, energy_net, energy_residual, q, loss, furnace_storage, rejected,
                   removed, rejected - removed, shaft];
    // Python raises where a division by zero hides behind a later clamp; a value that is not finite goes back to it.
    if new_state.iter().chain(balance.iter()).all(|v| v.is_finite()) { Some((new_state, balance)) } else { None }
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
    m.add_function(wrap_pyfunction!(steam_for, m)?)?;
    m.add_function(wrap_pyfunction!(coal_for, m)?)?;
    m.add_function(wrap_pyfunction!(spray_for, m)?)?;
    m.add_function(wrap_pyfunction!(pump_current, m)?)?;
    m.add_function(wrap_pyfunction!(plant_advance, m)?)?;
    Ok(())
}

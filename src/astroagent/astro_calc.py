"""Astropy-backed exact astrophysics, coordinate, cosmology, unit, and observability calculator."""

from __future__ import annotations

import math
from typing import Any, Literal

import astropy.constants as const
import astropy.units as u
from astropy.coordinates import AltAz, EarthLocation, SkyCoord, get_body
from astropy.cosmology import Planck18
from astropy.time import Time
from pydantic import BaseModel, ConfigDict, Field

ASTRO_CALC_TOOL_NAMES = frozenset({"astronomy_calculator"})

OBSERVATORY_PRESETS: dict[str, tuple[str, float, float, float]] = {
    "xinglong": ("国家天文台兴隆观测基地 (Xinglong)", 40.3933, 117.5750, 960.0),
    "lenghu": ("青海冷湖赛什腾山观测基地 (Lenghu)", 38.6068, 93.8961, 4200.0),
    "lijiang": ("云南天文台丽江高美古观测站 (Lijiang)", 26.6951, 100.0300, 3193.0),
    "maunakea": ("Maunakea Observatory", 19.8207, -155.4681, 4205.0),
    "paranal": ("ESO Paranal Observatory", -24.6275, -70.4044, 2635.0),
    "palomar": ("Palomar Observatory", 33.3563, -116.8650, 1712.0),
    "lapalma": ("Roque de los Muchachos (La Palma)", 28.7636, -17.8947, 2396.0),
    "siding_spring": ("Siding Spring Observatory", -31.2770, 149.0661, 1165.0),
}


class AstronomyCalculatorQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    operation: Literal[
        "coordinate_transform",
        "angular_separation",
        "distance_modulus",
        "cosmology",
        "unit_convert",
        "blackbody",
        "observability",
    ] = Field(description="要执行的精确天文物理计算类型。")
    # Coordinates (ICRS deg or HMS/DMS string)
    ra: float | str | None = Field(
        default=None, description="目标赤经（ICRS 度数，或 'HH:MM:SS.s' / 'HHhMMmSSs'）。"
    )
    dec: float | str | None = Field(
        default=None, description="目标赤纬（ICRS 度数，或 '+DD:MM:SS.s' / '+DDdMMmSSs'）。"
    )
    ra2: float | str | None = Field(
        default=None, description="第二个目标赤经（仅 angular_separation）。"
    )
    dec2: float | str | None = Field(
        default=None, description="第二个目标赤纬（仅 angular_separation）。"
    )
    # Distance & magnitude
    parallax_mas: float | None = Field(default=None, description="视差（毫角秒 mas，需 > 0）。")
    distance_pc: float | None = Field(default=None, description="距离（秒差距 pc，需 > 0）。")
    apparent_mag: float | None = Field(default=None, description="视星等 m。")
    absolute_mag: float | None = Field(default=None, description="绝对星等 M。")
    extinction_mag: float = Field(
        default=0.0, ge=0.0, le=30.0, description="消光 A（星等，默认 0）。"
    )
    # Cosmology
    redshift: float | None = Field(default=None, ge=0.0, le=50.0, description="宇宙学红移 z。")
    # Unit conversion
    value: float | None = Field(default=None, description="待换算的数值。")
    from_unit: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "源单位，如 nm, um, Angstrom, GHz, eV, keV, pc, ly, AU, M_sun, L_sun, Jy, km/s。"
        ),
    )
    to_unit: str | None = Field(default=None, max_length=64, description="目标单位。")
    # Blackbody
    temperature_k: float | None = Field(
        default=None, gt=0.0, le=1e9, description="黑体温度 T（开尔文 K）。"
    )
    radius_rsun: float | None = Field(
        default=None, gt=0.0, description="可选恒星半径（太阳半径 R_sun）。"
    )
    # Observability
    utc_time: str | None = Field(
        default=None,
        max_length=64,
        description="观测 UTC 时间（ISO 格式如 2026-05-01T14:00:00Z；留空取当前 UTC）。",
    )
    observatory: str | None = Field(
        default=None,
        max_length=64,
        description=(
            "预设天文台名称：xinglong / lenghu / lijiang / maunakea / paranal / "
            "palomar / lapalma / siding_spring。"
        ),
    )
    lat_deg: float | None = Field(
        default=None, ge=-90.0, le=90.0, description="自定义观测地纬度（度，北纬为正）。"
    )
    lon_deg: float | None = Field(
        default=None, ge=-180.0, le=180.0, description="自定义观测地经度（度，东经为正）。"
    )
    elevation_m: float = Field(default=0.0, ge=-500.0, le=9000.0, description="观测地海拔（米）。")


def _parse_skycoord(ra: float | str | None, dec: float | str | None) -> SkyCoord:
    if ra is None or dec is None:
        raise ValueError("请同时提供 ra 与 dec 坐标。")
    if isinstance(ra, (int, float)) and isinstance(dec, (int, float)):
        return SkyCoord(ra=float(ra) * u.deg, dec=float(dec) * u.deg, frame="icrs")
    ra_s = str(ra).strip()
    dec_s = str(dec).strip()
    try:
        return SkyCoord(ra=float(ra_s) * u.deg, dec=float(dec_s) * u.deg, frame="icrs")
    except ValueError:
        return SkyCoord(ra_s, dec_s, unit=(u.hourangle, u.deg), frame="icrs")


def _resolve_unit(name: str) -> u.UnitBase:
    cleaned = name.strip()
    aliases = {
        "angstrom": "AA",
        "Angstrom": "AA",
        "Å": "AA",
        "um": "um",
        "µm": "um",
        "μm": "um",
        "M_sun": "Msun",
        "Msun": "Msun",
        "M_earth": "Mearth",
        "R_sun": "Rsun",
        "Rsun": "Rsun",
        "L_sun": "Lsun",
        "Lsun": "Lsun",
        "AU": "au",
        "ly": "lyr",
    }
    return u.Unit(aliases.get(cleaned, cleaned))


def execute_astronomy_calculator(query: AstronomyCalculatorQuery) -> dict[str, Any]:
    op = query.operation
    try:
        if op == "coordinate_transform":
            c = _parse_skycoord(query.ra, query.dec)
            gal = c.galactic
            ecl = c.barycentricmeanecliptic
            return {
                "status": "success",
                "operation": op,
                "engine": "Astropy",
                "icrs": {
                    "ra_deg": round(float(c.ra.deg), 8),
                    "dec_deg": round(float(c.dec.deg), 8),
                    "hms_dms": c.to_string("hmsdms", precision=3),
                    "colon_hms_dms": c.to_string("hmsdms", sep=":", precision=3),
                },
                "galactic": {
                    "l_deg": round(float(gal.l.deg), 6),
                    "b_deg": round(float(gal.b.deg), 6),
                },
                "ecliptic": {
                    "lon_deg": round(float(ecl.lon.deg), 6),
                    "lat_deg": round(float(ecl.lat.deg), 6),
                },
            }

        if op == "angular_separation":
            c1 = _parse_skycoord(query.ra, query.dec)
            c2 = _parse_skycoord(query.ra2, query.dec2)
            sep = c1.separation(c2)
            pa = c1.position_angle(c2)
            return {
                "status": "success",
                "operation": op,
                "engine": "Astropy",
                "separation_deg": round(float(sep.deg), 8),
                "separation_arcmin": round(float(sep.arcmin), 6),
                "separation_arcsec": round(float(sep.arcsec), 4),
                "position_angle_deg": round(float(pa.deg), 4),
                "target_1": c1.to_string("hmsdms", precision=2),
                "target_2": c2.to_string("hmsdms", precision=2),
            }

        if op == "distance_modulus":
            dist_pc = query.distance_pc
            plx = query.parallax_mas
            if dist_pc is None and plx is not None:
                if plx <= 0:
                    return {"status": "error", "message": "parallax_mas 必须大于 0。"}
                dist_pc = 1000.0 / plx
            elif dist_pc is not None and dist_pc <= 0:
                return {"status": "error", "message": "distance_pc 必须大于 0。"}
            elif (
                dist_pc is None
                and query.apparent_mag is not None
                and query.absolute_mag is not None
            ):
                mu = query.apparent_mag - query.absolute_mag - query.extinction_mag
                dist_pc = 10.0 ** ((mu + 5.0) / 5.0)
            if dist_pc is None:
                return {
                    "status": "error",
                    "message": (
                        "请提供 parallax_mas、distance_pc，或同时提供 apparent_mag 与 "
                        "absolute_mag。"
                    ),
                }
            mu = 5.0 * math.log10(dist_pc) - 5.0
            out: dict[str, Any] = {
                "status": "success",
                "operation": op,
                "engine": "Astropy/Math",
                "distance_pc": round(dist_pc, 6),
                "distance_kpc": round(dist_pc / 1000.0, 6),
                "distance_ly": round(float((dist_pc * u.pc).to(u.lyr).value), 6),
                "parallax_mas": round(1000.0 / dist_pc, 6),
                "distance_modulus_mag": round(mu, 5),
                "extinction_mag": query.extinction_mag,
                "assumptions": (
                    "几何视差倒数近似（d = 1000/parallax pc），未做零点偏移或贝叶斯先验校正。"
                ),
            }
            if query.apparent_mag is not None:
                out["apparent_mag"] = query.apparent_mag
                out["absolute_mag"] = round(query.apparent_mag - mu - query.extinction_mag, 5)
            elif query.absolute_mag is not None:
                out["absolute_mag"] = query.absolute_mag
                out["apparent_mag"] = round(query.absolute_mag + mu + query.extinction_mag, 5)
            return out

        if op == "cosmology":
            if query.redshift is None:
                return {"status": "error", "message": "cosmology 计算需要提供 redshift (z >= 0)。"}
            z = float(query.redshift)
            d_l = Planck18.luminosity_distance(z).to(u.Mpc).value
            d_a = Planck18.angular_diameter_distance(z).to(u.Mpc).value
            d_c = Planck18.comoving_distance(z).to(u.Mpc).value
            t_lb = Planck18.lookback_time(z).to(u.Gyr).value
            age_z = Planck18.age(z).to(u.Gyr).value
            scale_kpc = Planck18.kpc_proper_per_arcmin(z).to(u.kpc / u.arcsec).value
            mu_cosmo = float(Planck18.distmod(z).value) if z > 0 else 0.0
            return {
                "status": "success",
                "operation": op,
                "cosmology": "Planck18 (FlatLambdaCDM: H0=67.66 km/s/Mpc, Om0=0.30966)",
                "redshift_z": z,
                "luminosity_distance_Mpc": round(float(d_l), 4),
                "angular_diameter_distance_Mpc": round(float(d_a), 4),
                "comoving_distance_Mpc": round(float(d_c), 4),
                "distance_modulus_mag": round(mu_cosmo, 4),
                "lookback_time_Gyr": round(float(t_lb), 5),
                "universe_age_at_z_Gyr": round(float(age_z), 5),
                "scale_kpc_per_arcsec": round(float(scale_kpc), 5),
            }

        if op == "unit_convert":
            if query.value is None or not query.from_unit or not query.to_unit:
                return {
                    "status": "error",
                    "message": "unit_convert 需要 value、from_unit 和 to_unit。",
                }
            u_from = _resolve_unit(query.from_unit)
            u_to = _resolve_unit(query.to_unit)
            q_val = float(query.value) * u_from
            try:
                converted = q_val.to(u_to)
                equiv = "direct"
            except u.UnitConversionError:
                converted = q_val.to(u_to, equivalencies=u.spectral())
                equiv = "spectral (E = h*nu = h*c/lambda)"
            return {
                "status": "success",
                "operation": op,
                "engine": "Astropy Units",
                "input": f"{query.value} {u_from}",
                "output_value": float(converted.value),
                "output_unit": str(converted.unit),
                "formatted": f"{converted.value:.8g} {converted.unit}",
                "equivalency": equiv,
            }

        if op == "blackbody":
            if query.temperature_k is None:
                return {
                    "status": "error",
                    "message": ("blackbody 计算需要提供 temperature_k（K）。"),
                }
            t_k = float(query.temperature_k) * u.K
            # Wien displacement law: lambda_peak * T = 2.897771955e-3 m K
            lam_peak_m = (2.897771955e-3 * u.m * u.K) / t_k
            flux_si = const.sigma_sb * (t_k**4)
            flux_cgs = flux_si.to(u.erg / (u.s * u.cm**2))
            e_peak_ev = (const.h * const.c / lam_peak_m).to(u.eV)
            out_bb: dict[str, Any] = {
                "status": "success",
                "operation": op,
                "engine": "Astropy Constants",
                "temperature_K": float(query.temperature_k),
                "wien_peak_nm": round(float(lam_peak_m.to(u.nm).value), 4),
                "wien_peak_um": round(float(lam_peak_m.to(u.um).value), 6),
                "peak_photon_energy_eV": round(float(e_peak_ev.value), 5),
                "bolometric_surface_flux_W_m2": float(f"{flux_si.value:.6e}"),
                "bolometric_surface_flux_erg_s_cm2": float(f"{flux_cgs.value:.6e}"),
            }
            if query.radius_rsun is not None:
                r_m = float(query.radius_rsun) * const.R_sun
                lum = 4.0 * math.pi * (r_m**2) * flux_si
                lum_lsun = (lum / const.L_sun).decompose().value
                m_bol = 4.74 - 2.5 * math.log10(float(lum_lsun))
                out_bb["radius_Rsun"] = query.radius_rsun
                out_bb["luminosity_Lsun"] = float(f"{lum_lsun:.6g}")
                out_bb["bolometric_absolute_mag"] = round(m_bol, 4)
            return out_bb

        if op == "observability":
            c = _parse_skycoord(query.ra, query.dec)
            t = Time(query.utc_time) if query.utc_time else Time.now()
            site_label = "自定义台址"
            if query.observatory:
                key = query.observatory.strip().lower().replace(" ", "_")
                preset = OBSERVATORY_PRESETS.get(key)
                if preset is None:
                    presets = ", ".join(OBSERVATORY_PRESETS)
                    return {
                        "status": "error",
                        "message": (
                            f"未知预设天文台 '{query.observatory}'"
                            f"；可选：{presets}"
                            "，或直接传 lat_deg/lon_deg。"
                        ),
                    }
                site_label, lat, lon, elev = preset
            elif query.lat_deg is not None and query.lon_deg is not None:
                lat, lon, elev = query.lat_deg, query.lon_deg, query.elevation_m
            else:
                site_label, lat, lon, elev = OBSERVATORY_PRESETS["xinglong"]
            loc = EarthLocation(lat=lat * u.deg, lon=lon * u.deg, height=elev * u.m)
            altaz = c.transform_to(AltAz(obstime=t, location=loc))
            alt_deg = float(altaz.alt.deg)
            az_deg = float(altaz.az.deg)
            airmass = round(float(altaz.secz.value), 4) if alt_deg > 5.0 else None
            moon = get_body("moon", t, loc)
            sun = get_body("sun", t, loc)
            sun_alt = float(sun.transform_to(AltAz(obstime=t, location=loc)).alt.deg)
            moon_sep = float(c.separation(moon).deg)
            twilight = (
                "天文黑夜 (sun < -18°)"
                if sun_alt < -18
                else "航海/天文晨昏蒙影 (-18° ~ -6°)"
                if sun_alt < -6
                else "民用晨昏蒙影 (-6° ~ 0°)"
                if sun_alt < 0
                else "白天 (sun >= 0°)"
            )
            return {
                "status": "success",
                "operation": op,
                "engine": "Astropy AltAz",
                "observatory": site_label,
                "location": {"lat_deg": lat, "lon_deg": lon, "elevation_m": elev},
                "utc_time": t.iso,
                "target_icrs": c.to_string("hmsdms", precision=2),
                "altitude_deg": round(alt_deg, 3),
                "azimuth_deg": round(az_deg, 3),
                "above_horizon": alt_deg > 0.0,
                "observable_above_20deg": alt_deg >= 20.0 and sun_alt < -12.0,
                "airmass_secz": airmass,
                "sun_altitude_deg": round(sun_alt, 2),
                "sky_condition": twilight,
                "moon_separation_deg": round(moon_sep, 2),
            }

        return {"status": "error", "message": f"不支持的计算类型：{op}"}
    except Exception as exc:
        return {
            "status": "error",
            "code": "astronomy_calc_error",
            "message": f"天文计算参数错误：{exc}",
        }

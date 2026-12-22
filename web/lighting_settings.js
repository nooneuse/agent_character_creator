// SPDX-License-Identifier: Apache-2.0
// Keep each viewer's reference light. Only the assembly renderer uses ACES exposure.
export const profiles = {
  candidates: { fill: 1.55, direct: 1.1, position: [2.2, 3.2, 3], background: 0xf1f3f9 },
  groups: { fill: 1.55, direct: 1, position: [2, 3.5, 3], background: 0xf1f3f9 },
  assembly: { fill: 1.85, direct: 0.65, position: [1.2, 2.2, 3], background: 0xe5e7ef,
    rim: 0.55, back: [-1.5, 1.8, -3], environment: 0.85, exposure: 1.05 },
  vrm: { fill: 0.95, direct: 1.35, position: [1.2, 2.4, 3], background: 0xe5e7ef,
    rim: 0.35, back: [-1.2, 1.6, -2.5], environment: 0.72 },
  weights: { fill: 2.15, direct: 1.45, position: [0, 0.6, 1], background: 0xe6eaf3 },
};
export const backgrounds = { light: "#e5e7ef", mid: "#949aa9", dark: "#414658" };
// Live viewports can follow the UI without changing inspection lights or exports.
export function previewBackground(profile, choice, theme) {
  if (choice === "auto") return theme === "dark" ? backgrounds.dark : profiles[profile].background;
  return backgrounds[choice];
}

export const presets = {
  original: { Power: 100, Contrast: 0, Azimuth: 22, Elevation: 34, Kelvin: 6500, bg: "light", native: true },
  soft: { Power: 66, Contrast: 32, Azimuth: -35, Elevation: 30, Kelvin: 5500, bg: "light", native: false },
  contour: { Power: 63, Contrast: 80, Azimuth: -62, Elevation: 24, Kelvin: 6500, bg: "dark", native: false },
};

export function angles(profile) {
  const [x, y, z] = profiles[profile].position;
  return { Azimuth: Math.round(Math.atan2(x, z) * 180 / Math.PI),
    Elevation: Math.round(Math.atan2(y, Math.hypot(x, z)) * 180 / Math.PI) };
}

// NoToneMapping ignores renderer exposure. Scale the lights there, and only
// scale exposure on the ACES renderer so emissive surfaces change with it.
export function resolveLighting(profile, settings, { gray = false, neutral = false, background } = {}) {
  const p = profiles[profile];
  const power = p.exposure ? 1 : settings.Power / 100;
  const t = settings.Contrast / 100;
  return {
    direct: (p.direct + t * 1.55) * power,
    fill: p.fill * (1 - t * 0.90) * power,
    rim: (p.rim ?? 0) * power,
    environment: (gray ? 0.22 : p.environment ?? 1) * (1 - t * 0.85) * power,
    exposure: p.exposure ? (gray ? 0.8 : p.exposure) * settings.Power / 100 : 1,
    kelvin: neutral || profile === "weights" ? 6500 : settings.Kelvin,
    background: settings.bg === "light" ? background ?? p.background : backgrounds[settings.bg],
  };
}

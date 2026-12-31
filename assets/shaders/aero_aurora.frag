#include <flutter/runtime_effect.glsl>

uniform vec2 uSize;
uniform float uTime;
uniform float uLightMode; // 1.0 = Windows 7 Frutiger Aero Crystal, 0.0 = Vista Ultimate Smoked Aurora

out vec4 fragColor;

float aeroRibbon(vec2 uv, float freq, float amp, float slope, float offset, float width, float phase) {
    float curve = offset + (uv.x - 0.5) * slope
        + sin(uv.x * freq + phase) * amp
        + cos(uv.x * (freq * 0.55) - phase * 0.65) * (amp * 0.45);
    float d = abs(uv.y - curve);
    return exp(-pow(d / width, 2.0));
}

// Translucent 3D Frutiger Aero glass orb / water bubble with rim refraction + upper-left specular
vec2 glassOrb(vec2 p, vec2 center, float radius) {
    vec2 diff = p - center;
    float d = length(diff);
    float body = smoothstep(radius, radius * 0.15, d) * 0.35;
    float rim = exp(-pow((d - radius * 0.90) / (radius * 0.14), 2.0));
    vec2 specCenter = center + vec2(-radius * 0.30, -radius * 0.32);
    float spec = exp(-dot(p - specCenter, p - specCenter) / (radius * radius * 0.08));
    float lowerCaustic = exp(-dot(p - (center + vec2(radius * 0.24, radius * 0.34)), p - (center + vec2(radius * 0.24, radius * 0.34))) / (radius * radius * 0.16));
    return vec2(body + rim * 0.55 + lowerCaustic * 0.35, spec * 0.95 + rim * 0.40);
}

void main() {
    vec2 uv = FlutterFragCoord().xy / max(uSize, vec2(1.0));
    float aspect = uSize.x / max(uSize.y, 1.0);
    vec2 p = vec2((uv.x - 0.5) * aspect, uv.y - 0.5);
    float t = uTime * 0.16;

    // -----------------------------------------------------------------------
    // 1. LIGHT MODE: Authentic Windows 7 Harmony / Frutiger Aero Sky Wallpaper
    //    Vivid cerulean sky, silky white-aqua aurora ribbons, sunlit emerald
    //    horizon, and luminous floating water-glass bokeh spheres so Aero
    //    BackdropFilter window frames visibly refract color & light!
    // -----------------------------------------------------------------------
    vec3 skyTopLeft   = vec3(0.035, 0.376, 0.804);  // #0960CD Deep Win7 Azure
    vec3 skyTopRight  = vec3(0.098, 0.620, 0.922);  // #199EEB Cerulean Sky
    vec3 skyMid       = vec3(0.180, 0.776, 0.910);  // #2EC6E8 Frutiger Aqua
    vec3 meadowBot    = vec3(0.243, 0.824, 0.647);  // #3ED2A5 Sunlit Emerald Aqua
    vec3 sunlitCorner = vec3(0.608, 0.949, 0.788);  // #9BF2C9 Fresh Meadow Bloom

    vec3 lightBg = mix(skyTopLeft, skyTopRight, smoothstep(0.0, 1.0, uv.x));
    lightBg = mix(lightBg, skyMid, smoothstep(0.12, 0.68, uv.y));
    lightBg = mix(lightBg, meadowBot, smoothstep(0.55, 1.0, uv.y * 0.85 + uv.x * 0.25));
    float sunBloom = exp(-dot(uv - vec2(0.82, 0.88), uv - vec2(0.82, 0.88)) * 2.6);
    lightBg = mix(lightBg, sunlitCorner, clamp(sunBloom * 0.72, 0.0, 0.72));

    // Sweeping silky Windows 7 Harmony ribbons
    float r1 = aeroRibbon(uv, 3.2, 0.085, -0.32, 0.28, 0.14, t);
    float r1Crest = aeroRibbon(uv, 3.2, 0.085, -0.32, 0.28, 0.028, t);
    float r2 = aeroRibbon(uv, 4.1, 0.065, -0.18, 0.50, 0.16, -t * 0.75 + 1.5);
    float r2Crest = aeroRibbon(uv, 4.1, 0.065, -0.18, 0.50, 0.024, -t * 0.75 + 1.5);
    float r3 = aeroRibbon(uv, 2.5, 0.095, 0.24, 0.74, 0.18, t * 0.55 + 2.8);

    // Sunlit diagonal caustics fanning from upper-right
    float rayAngle = uv.x * 0.78 - uv.y * 0.52;
    float rays = (0.5 + 0.5 * sin(rayAngle * 14.0 + t * 0.4)) * smoothstep(1.1, 0.0, length(uv - vec2(0.85, 0.05)));

    vec3 lightColor = lightBg;
    lightColor += vec3(0.42, 0.90, 1.00) * r1 * 0.32;
    lightColor += vec3(0.95, 0.99, 1.00) * r1Crest * 0.42;
    lightColor += vec3(0.48, 0.98, 0.85) * r2 * 0.28;
    lightColor += vec3(0.96, 1.00, 0.99) * r2Crest * 0.34;
    lightColor += vec3(0.65, 1.00, 0.78) * r3 * 0.26;
    lightColor += vec3(0.90, 0.98, 1.00) * rays * 0.12;

    // Translucent floating Frutiger Aero water-glass spheres
    vec2 o1 = glassOrb(p, vec2(-0.32 * aspect + 0.03 * sin(t), -0.26 + 0.02 * cos(t)), 0.19);
    vec2 o2 = glassOrb(p, vec2(0.30 * aspect, -0.14 + 0.03 * sin(t * 0.8)), 0.14);
    vec2 o3 = glassOrb(p, vec2(0.18 * aspect + 0.02 * cos(t), 0.28), 0.22);
    vec2 o4 = glassOrb(p, vec2(-0.18 * aspect, 0.20 + 0.02 * sin(t * 1.1)), 0.11);
    vec2 o5 = glassOrb(p, vec2(-0.04 * aspect, -0.34), 0.08);

    float orbTint = o1.x + o2.x + o3.x + o4.x + o5.x;
    float orbSpec = o1.y + o2.y + o3.y + o4.y + o5.y;
    lightColor += vec3(0.45, 0.92, 1.00) * orbTint * 0.30;
    lightColor += vec3(1.00, 1.00, 1.00) * orbSpec * 0.44;
    lightColor = clamp(lightColor, 0.0, 1.0);

    // -----------------------------------------------------------------------
    // 2. DARK MODE: Authentic Windows Vista Ultimate Aurora / Dark Aero Glass
    //    Deep sapphire-midnight canvas swept by vivid emerald & electric
    //    cobalt aurora ribbons so smoked DWM glass visibly refracts light!
    // -----------------------------------------------------------------------
    vec3 darkTop = vec3(0.016, 0.067, 0.157);  // #041128
    vec3 darkMid = vec3(0.027, 0.149, 0.282);  // #072648
    vec3 darkBot = vec3(0.012, 0.055, 0.118);  // #030E1E
    vec3 darkColor = mix(darkTop, darkMid, smoothstep(0.0, 0.55, uv.y));
    darkColor = mix(darkColor, darkBot, smoothstep(0.55, 1.0, uv.y));

    // Luminous Vista Ultimate emerald + electric sapphire aurora curtains
    darkColor += vec3(0.06, 0.58, 0.98) * r1 * 0.58;
    darkColor += vec3(0.62, 0.92, 1.00) * r1Crest * 0.42;
    darkColor += vec3(0.04, 0.86, 0.68) * r2 * 0.54;
    darkColor += vec3(0.68, 1.00, 0.90) * r2Crest * 0.34;
    darkColor += vec3(0.10, 0.46, 0.88) * r3 * 0.44;
    darkColor += vec3(0.18, 0.72, 0.95) * rays * 0.14;
    darkColor += vec3(0.14, 0.76, 0.92) * orbTint * 0.24;
    darkColor += vec3(0.80, 0.96, 1.00) * orbSpec * 0.32;
    darkColor = clamp(darkColor, 0.0, 1.0);

    vec3 finalRgb = mix(darkColor, lightColor, clamp(uLightMode, 0.0, 1.0));
    fragColor = vec4(finalRgb, 1.0);
}

#include <flutter/runtime_effect.glsl>

uniform vec2 uSize;
uniform float uTime;
uniform float uLightMode; // 0.0 = Aero Obsidian, 1.0 = Aero Crystal

out vec4 fragColor;

// Smooth Frutiger Aero / Windows Vista & 7 aurora ribbon + soft optical caustics
float ribbon(vec2 uv, float freq, float amp, float offset, float width, float phase) {
    float wave = sin(uv.x * freq + phase) * amp + cos(uv.x * (freq * 0.52) - phase * 0.7) * (amp * 0.55);
    float d = abs(uv.y - (offset + wave));
    return exp(-pow(d / width, 2.0));
}

void main() {
    vec2 uv = FlutterFragCoord().xy / max(uSize, vec2(1.0));
    float t = uTime * 0.14;

    // Dark theme: Aero Obsidian (deep sapphire-obsidian + cyan/aqua/emerald aurora)
    vec3 darkTop = vec3(0.031, 0.055, 0.094);     // #080E18
    vec3 darkMid = vec3(0.055, 0.102, 0.165);     // #0E1A2A
    vec3 darkBot = vec3(0.027, 0.043, 0.075);     // #070B13
    vec3 darkBase = mix(darkTop, darkMid, smoothstep(0.0, 0.58, uv.y));
    darkBase = mix(darkBase, darkBot, smoothstep(0.55, 1.0, uv.y));

    float r1 = ribbon(uv, 3.1, 0.085, 0.24, 0.22, t);
    float r2 = ribbon(uv, 4.4, 0.065, 0.44, 0.17, -t * 0.8 + 1.4);
    float r3 = ribbon(uv, 2.4, 0.100, 0.68, 0.26, t * 0.6 + 3.1);

    // Soft glass-orb caustic blooms
    float orb1 = exp(-dot(uv - vec2(0.18 + 0.04 * sin(t), 0.16), uv - vec2(0.18 + 0.04 * sin(t), 0.16)) * 4.5);
    float orb2 = exp(-dot(uv - vec2(0.84, 0.28 + 0.05 * cos(t * 0.9)), uv - vec2(0.84, 0.28 + 0.05 * cos(t * 0.9))) * 3.8);
    float orb3 = exp(-dot(uv - vec2(0.56, 0.86), uv - vec2(0.56, 0.86)) * 3.2);

    vec3 darkColor = darkBase;
    darkColor += vec3(0.07, 0.44, 0.68) * (r1 * 0.34 + orb1 * 0.26);
    darkColor += vec3(0.12, 0.72, 0.68) * (r2 * 0.22 + orb2 * 0.20);
    darkColor += vec3(0.10, 0.32, 0.58) * (r3 * 0.24 + orb3 * 0.18);

    // Subtle crisp glass sheen arc near upper horizon
    float sheen = smoothstep(0.52, 0.0, uv.y) * smoothstep(0.0, 0.85, 1.0 - abs(uv.x - 0.5) * 1.4);
    darkColor += vec3(0.22, 0.62, 0.86) * sheen * 0.06;

    // Light theme: Aero Crystal (sky-pearl Frutiger Aero liquid light)
    vec3 lightTop = vec3(0.765, 0.875, 0.969);    // #C3DFF7
    vec3 lightMid = vec3(0.894, 0.949, 0.988);    // #E4F2FC
    vec3 lightBot = vec3(0.824, 0.902, 0.965);    // #D2E6F6
    vec3 lightBase = mix(lightTop, lightMid, smoothstep(0.0, 0.55, uv.y));
    lightBase = mix(lightBase, lightBot, smoothstep(0.55, 1.0, uv.y));

    vec3 lightColor = lightBase;
    lightColor = mix(lightColor, vec3(0.42, 0.80, 0.96), clamp(r1 * 0.28 + orb1 * 0.22, 0.0, 0.42));
    lightColor = mix(lightColor, vec3(0.36, 0.88, 0.84), clamp(r2 * 0.22 + orb2 * 0.18, 0.0, 0.34));
    lightColor = mix(lightColor, vec3(0.97, 0.99, 1.00), clamp(r3 * 0.35 + sheen * 0.25, 0.0, 0.48));

    vec3 finalRgb = mix(darkColor, lightColor, clamp(uLightMode, 0.0, 1.0));
    fragColor = vec4(finalRgb, 1.0);
}

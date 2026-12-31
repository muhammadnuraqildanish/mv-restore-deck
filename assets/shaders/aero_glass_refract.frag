#include <flutter/runtime_effect.glsl>

// Required by Flutter Impeller ImageFilter.shader contract:
// Index 0..1: auto-filled by Impeller with bound texture size
uniform vec2 uSize;
// Index 2..8: live physical light rig, scroll parallax, Z-depth plane & optics
uniform float uLightX;        // [-1, 1] unified virtual light X (gyro / cursor)
uniform float uLightY;        // [-1, 1] unified virtual light Y (gyro / cursor)
uniform float uScrollPhase;   // live scroll parallax offset
uniform float uElevation;     // 1.0 = base window, 1.6 = elevated modal/Superbar
uniform float uIsDark;        // 0.0 = Win7 Aero Crystal, 1.0 = Vista Smoked Aero
uniform float uCornerRadius;  // outer rounded bevel radius in pixels
uniform float uGrainStrength; // 0.0..1.0 procedural frosted crystal micro-grain

uniform sampler2D uTextureInput;

out vec4 fragColor;

float sdRoundBox(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - b + vec2(r);
    return min(max(q.x, q.y), 0.0) + length(max(q, 0.0)) - r;
}

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

vec2 toTexUv(vec2 uv) {
    vec2 c = clamp(uv, vec2(0.002), vec2(0.998));
#ifdef IMPELLER_TARGET_OPENGLES
    c.y = 1.0 - c.y;
#endif
    return c;
}

void main() {
    vec2 sz = max(uSize, vec2(2.0));
    vec2 frag = FlutterFragCoord().xy;
    vec2 uv = frag / sz;

    // Signed distance & outward 2D bevel normal for true crystal glass rim optics
    vec2 halfSz = sz * 0.5;
    vec2 p = frag - halfSz;
    float r = clamp(uCornerRadius, 2.0, min(halfSz.x, halfSz.y) * 0.45);
    float dist = sdRoundBox(p, halfSz, r);

    // Analytical outward normal via finite difference of SDF
    float eps = 1.5;
    vec2 grad = vec2(
        sdRoundBox(p + vec2(eps, 0.0), halfSz, r) - sdRoundBox(p - vec2(eps, 0.0), halfSz, r),
        sdRoundBox(p + vec2(0.0, eps), halfSz, r) - sdRoundBox(p - vec2(0.0, eps), halfSz, r)
    );
    float gLen = length(grad);
    vec2 normal2d = gLen > 0.0001 ? (grad / gLen) : vec2(0.0, -1.0);

    // Bevel rim thickness scales subtly with Z-depth plane (uElevation)
    float bevelWidth = mix(14.0, 22.0, clamp((uElevation - 1.0) * 1.2, 0.0, 1.0));
    float inset = max(0.0, -dist);
    float edgeFactor = smoothstep(bevelWidth, 0.0, inset);
    float rimSharp = smoothstep(4.5, 0.0, inset);

    // 1. Live-pixel optical refraction + subtle RGB chromatic dispersion at beveled rim
    float refractPx = edgeFactor * edgeFactor * 9.5 * uElevation;
    vec2 baseShift = (-normal2d * refractPx) / sz;
    vec2 dispShift = (normal2d * (edgeFactor * 2.4 * uElevation)) / sz;

    float rCh = texture(uTextureInput, toTexUv(uv + baseShift + dispShift)).r;
    vec4 gSample = texture(uTextureInput, toTexUv(uv + baseShift));
    float bCh = texture(uTextureInput, toTexUv(uv + baseShift - dispShift)).b;
    vec3 refracted = vec3(rCh, gSample.g, bCh);

    // 2. Unified 3D virtual light source (gyroscope / cursor) + anisotropic bevel normal glint
    vec2 lightDir = normalize(vec2(uLightX * 0.9 - 0.25, uLightY * 0.9 - 0.55));
    float ndotl = dot(normal2d, lightDir);
    float directionalRim = clamp(ndotl, 0.0, 1.0) * rimSharp;
    float shadowRim = clamp(-ndotl, 0.0, 1.0) * rimSharp;

    // 3. Parallax Windows 7 diagonal Aero glare streaks driven by tilt/cursor & scroll
    float parallax = uLightX * 0.22 + uScrollPhase * 0.14;
    float diag = uv.x + uv.y * 0.48 - parallax;
    float band1 = exp(-pow((diag - 0.26) / 0.065, 2.0)) * 0.16;
    float band2 = exp(-pow((diag - 0.36) / 0.022, 2.0)) * 0.12;
    float band3 = exp(-pow((diag - 0.78) / 0.095, 2.0)) * 0.13;
    float glare = (band1 + band2 + band3) * mix(1.0, 0.72, uIsDark);

    // 4. Procedural etched frosted-crystal micro-grain
    float grain = (hash12(floor(frag) + vec2(uLightX * 7.0, uLightY * 7.0)) - 0.5)
        * 0.028 * uGrainStrength;

    // Compose refracted live pixels + Fresnel crystal specular + grain
    vec3 outRgb = refracted;
    outRgb += vec3(0.92, 0.97, 1.0) * (directionalRim * mix(0.36, 0.26, uIsDark));
    outRgb -= vec3(0.06, 0.10, 0.18) * (shadowRim * 0.22);
    outRgb += vec3(0.95, 0.99, 1.0) * glare;
    outRgb += vec3(grain);

    fragColor = vec4(clamp(outRgb, 0.0, 1.0), gSample.a);
}

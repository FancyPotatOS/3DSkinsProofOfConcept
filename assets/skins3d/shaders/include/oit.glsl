// Adapted from the supplied Minecraft Java 26.3 shader baseline.
// The entrypoint declares skinDeviceDepth before including this file.
#ifndef SKINS3D_OIT_GLSL
#define SKINS3D_OIT_GLSL

#ifdef OIT
    #include <minecraft:oit_common.glsl>

    #if defined(OIT_TRANSMITTANCE) || defined(OIT_ACCUMULATE)
        #include <minecraft:oit_depth_sample.glsl>
    #endif

    #if defined(OIT_DEPTH_BOUNDS)
        #include <minecraft:oit_depth_bounds.glsl>
    #elif defined(OIT_TRANSMITTANCE)
        #include <skins3d:oit_add_transmittance.glsl>
    #else
        #include <skins3d:oit_sample.glsl>
    #endif
#endif

void executeAlphaOnlyPhase(float deviceDepth, float alpha) {
    #ifdef OIT_DEPTH_BOUNDS
    if (alpha < 0.01) {
        discard;
    }
    calculateDepthBounds(deviceDepth, alpha);
    #elif defined(OIT_ADDITIVE)
    // Additive surfaces do not occlude, so they contribute nothing to the transmittance function. Discard to avoid writing to those targets.
    discard;
    #elif defined(OIT_TRANSMITTANCE)
    addTransmittance(1.0 - alpha);
    #endif
}

#endif

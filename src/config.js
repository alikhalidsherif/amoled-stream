(function attachConfig(global) {
    "use strict";

    // Single shared namespace for all simulator modules.
    const AMOLED = global.AMOLED || (global.AMOLED = {});

    // Default tuning values for the geometric and rendering pipeline.
    // These can be overridden when creating the renderer instance.
    AMOLED.DEFAULT_ENGINE_CONFIG = Object.freeze({
        // Explicit lattice pitch override in CSS pixels.
        // Keep null to let the engine auto-select density per screen size.
        pixelScale: null,

        // Auto density keeps subpixels visible while preserving image readability
        // across very small and very large displays.
        autoPixelScale: true,
        minPixelScale: 3.5,
        maxPixelScale: 11,
        targetLogicalWidth: 220,
        targetLogicalHeight: 132,

        // Vertical spacing factor for staggered rows.
        // < 1.0 packs rows tighter to mimic diamond PenTile packing.
        rowPitchFactor: 0.86,

        // Black matrix spacing ratio between neighboring subpixels.
        // Higher values create more visible pure-black separation.
        blackMatrixRatio: 0.22,

        // Shape size ratios before black-matrix trimming.
        greenSizeRatio: 0.80,
        diamondSizeRatio: 0.90,

        // Visibility of "off" subpixels. This keeps geometry visible
        // even when a channel value is 0, while staying dim.
        inactiveLevel: 0.035,

        // Brightness multiplier for active subpixels (0.0 - 1.0).
        // 1.0 = full brightness, lower values dim the display.
        activeLevel: 1.0,

        // Bloom/glow intensity (0.0 - 1.0). Adds a soft glow around
        // bright subpixels to simulate light bleed.
        bloomIntensity: 0.0,

        // Fallback source frame size before external input arrives.
        defaultFrameWidth: 220,
        defaultFrameHeight: 132,

        // Built-in backend stream settings.
        backendFrameEndpoint: "/api/frame",
        backendModesEndpoint: "/api/modes",
        backendHealthEndpoint: "/api/health",
        backendAutoStart: true,
        backendDefaultMode: "amoled-art",
        backendDefaultFps: 12,
        backendDefaultMediaPath: "assets/demo.ppm",
        backendDefaultSlideSeconds: 3,
        backendFrameDensity: 0.78,
        backendMinFrameWidth: 48,
        backendMaxFrameWidth: 320,
        backendMinFrameHeight: 36,
        backendMaxFrameHeight: 240,

        // DOM targets for the display system.
        containerSelector: "#display-shell",
        canvasSelector: "#display",

        // Limits extremely high DPR values for better performance.
        maxDevicePixelRatio: 2
    });
})(window);

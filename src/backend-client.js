(function attachBackendClient(global) {
    "use strict";

    const AMOLED = global.AMOLED || (global.AMOLED = {});

    class BackendFrameClient {
        constructor(options) {
            this.options = Object.assign({}, options || {});

            this.frameEndpoint = this.options.frameEndpoint || "/api/frame";
            this.modesEndpoint = this.options.modesEndpoint || "/api/modes";
            this.healthEndpoint = this.options.healthEndpoint || "/api/health";

            this.mode = this.options.mode || "amoled-art";
            this.fps = clampInt(this.options.fps, 1, 60, 18);
            this.width = clampInt(this.options.width, 16, 512, 220);
            this.height = clampInt(this.options.height, 16, 512, 132);
            this.mediaPath =
                typeof this.options.mediaPath === "string"
                    ? this.options.mediaPath.trim()
                    : "";
            this.slideSeconds = clampInt(this.options.slideSeconds, 1, 30, 3);

            this.running = false;
            this.timerId = null;
            this.inFlight = false;
            this.frameIndex = 0;
            this.onFrame =
                typeof this.options.onFrame === "function"
                    ? this.options.onFrame
                    : function noop() {};
            this.onStatus =
                typeof this.options.onStatus === "function"
                    ? this.options.onStatus
                    : function noop() {};
        }

        setMode(mode) {
            if (typeof mode === "string" && mode.length > 0) {
                this.mode = mode;
            }
        }

        setFps(fps) {
            this.fps = clampInt(fps, 1, 60, this.fps);
            if (this.running) {
                this.stop();
                this.start();
            }
        }

        setFrameSize(width, height) {
            this.width = clampInt(width, 16, 512, this.width);
            this.height = clampInt(height, 16, 512, this.height);
        }

        setMediaPath(mediaPath) {
            if (typeof mediaPath !== "string") {
                this.mediaPath = "";
                return;
            }
            this.mediaPath = mediaPath.trim();
        }

        setSlideSeconds(seconds) {
            this.slideSeconds = clampInt(seconds, 1, 30, this.slideSeconds);
        }

        async getHealth() {
            const response = await fetchJson(this.healthEndpoint);
            return response;
        }

        async getModes() {
            const response = await fetchJson(this.modesEndpoint);
            if (!response || !Array.isArray(response.modes)) {
                throw new Error("Backend modes response is invalid.");
            }
            return response.modes;
        }

        async getAssets(path) {
            const params = new URLSearchParams();
            if (path) {
                params.set("path", path);
            }
            const url = "/api/assets" + (params.toString() ? "?" + params.toString() : "");
            const response = await fetchJson(url);
            return response;
        }

        async uploadFile(file) {
            const formData = new FormData();
            formData.append("file", file, file.name);

            const response = await global.fetch("/api/upload", {
                method: "POST",
                body: formData
            });

            if (!response.ok) {
                const err = await response.json().catch(function () {
                    return { error: "upload failed" };
                });
                throw new Error(err.error || "HTTP " + response.status);
            }

            return response.json();
        }

        start() {
            if (this.running) {
                return;
            }

            this.running = true;
            const intervalMs = Math.max(1, Math.round(1000 / this.fps));
            this.onStatus("stream running");

            const tick = async () => {
                if (!this.running) {
                    return;
                }

                if (this.inFlight) {
                    return;
                }

                this.inFlight = true;

                try {
                    const payload = await this.fetchFrame();

                    if (!this.running) {
                        return;
                    }

                    this.frameIndex = payload.frame;
                    this.onFrame(payload);
                    this.onStatus(
                        "mode=" +
                            this.mode +
                            "  frame=" +
                            this.frameIndex +
                            "  " +
                            payload.width +
                            "x" +
                            payload.height +
                            "  " +
                            this.fps +
                            " fps"
                    );
                } catch (error) {
                    this.onStatus("backend error: " + error.message);
                } finally {
                    this.inFlight = false;
                }
            };

            tick();
            this.timerId = global.setInterval(tick, intervalMs);
        }

        stop() {
            this.running = false;
            this.inFlight = false;
            if (this.timerId !== null) {
                global.clearInterval(this.timerId);
                this.timerId = null;
            }
            this.onStatus("stream stopped");
        }

        async fetchFrame() {
            const params = new URLSearchParams();
            params.set("mode", this.mode);
            params.set("width", String(this.width));
            params.set("height", String(this.height));
            params.set("t", String(Date.now()));
            if (this.mediaPath) {
                params.set("media_path", this.mediaPath);
            }
            params.set("slide_seconds", String(this.slideSeconds));

            // Try binary endpoint first for better performance
            if (this._binarySupported !== false) {
                try {
                    return await this.fetchFrameBin(params);
                } catch (e) {
                    // Fall back to JSON if binary fails
                    this._binarySupported = false;
                }
            }

            const payload = await fetchJson(this.frameEndpoint + "?" + params.toString());

            validateFramePayload(payload);

            return {
                mode: payload.mode,
                frame: payload.frame,
                width: payload.width,
                height: payload.height,
                data: toUint8(payload.data),
                activeMedia:
                    typeof payload.active_media === "string"
                        ? payload.active_media
                        : ""
            };
        }

        async fetchFrameBin(params) {
            const url = "/api/frame-bin?" + params.toString();
            const response = await global.fetch(url, {
                method: "GET",
                cache: "no-store"
            });

            if (!response.ok) {
                throw new Error("HTTP " + response.status);
            }

            const buffer = await response.arrayBuffer();
            const view = new DataView(buffer);

            // First 2 bytes: header length
            const headerLen = view.getUint16(0);

            // Parse JSON header
            const headerBytes = new Uint8Array(buffer, 2, headerLen);
            const headerStr = new TextDecoder().decode(headerBytes);
            const header = JSON.parse(headerStr);

            // Remaining bytes: raw RGB data
            const rgbBytes = new Uint8Array(buffer, 2 + headerLen);

            return {
                mode: header.mode,
                frame: header.frame,
                width: header.width,
                height: header.height,
                data: new Uint8ClampedArray(rgbBytes),
                activeMedia:
                    typeof header.active_media === "string"
                        ? header.active_media
                        : ""
            };
        }
    }

    function validateFramePayload(payload) {
        if (!payload || typeof payload !== "object") {
            throw new Error("Frame payload missing.");
        }

        if (!Number.isInteger(payload.width) || payload.width <= 0) {
            throw new Error("Frame width is invalid.");
        }
        if (!Number.isInteger(payload.height) || payload.height <= 0) {
            throw new Error("Frame height is invalid.");
        }
        if (!Array.isArray(payload.data) && !(payload.data instanceof Uint8Array)) {
            throw new Error("Frame data is not an array.");
        }

        const expected = payload.width * payload.height * 3;
        if (payload.data.length !== expected) {
            throw new Error(
                "Frame data length mismatch: expected " + expected + ", got " + payload.data.length
            );
        }
    }

    function toUint8(values) {
        if (values instanceof Uint8ClampedArray) {
            return values;
        }
        if (values instanceof Uint8Array) {
            return new Uint8ClampedArray(values);
        }
        return new Uint8ClampedArray(values);
    }

    async function fetchJson(url) {
        const response = await global.fetch(url, {
            method: "GET",
            headers: {
                Accept: "application/json"
            },
            cache: "no-store"
        });

        if (!response.ok) {
            throw new Error("HTTP " + response.status + " from " + url);
        }

        return response.json();
    }

    function clampInt(value, min, max, fallback) {
        const n = Number(value);
        if (!Number.isFinite(n)) {
            return fallback;
        }
        const i = Math.round(n);
        if (i < min) return min;
        if (i > max) return max;
        return i;
    }

    AMOLED.BackendFrameClient = BackendFrameClient;
})(window);

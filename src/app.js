(function bootstrapAmoledSimulator(global) {
    "use strict";

    const AMOLED = global.AMOLED || (global.AMOLED = {});

    const ENGINE_CONFIG = AMOLED.DEFAULT_ENGINE_CONFIG;
    const AMOLEDRenderer = AMOLED.AMOLEDRenderer;
    const BackendFrameClient = AMOLED.BackendFrameClient;
    const createTestPattern = AMOLED.createTestPattern;

    if (!AMOLEDRenderer || !createTestPattern || !BackendFrameClient) {
        throw new Error("AMOLED simulator boot failed: modules are missing.");
    }

    const sim = new AMOLEDRenderer({
        containerSelector: "#display-shell",
        canvasSelector: "#display"
    });

    const ui = {
        panelToggle: document.getElementById("panel-toggle"),
        panel: document.getElementById("sim-ui"),
        modeSelect: document.getElementById("mode-select"),
        fpsInput: document.getElementById("fps-input"),
        mediaPathInput: document.getElementById("media-path-input"),
        slideSecondsInput: document.getElementById("slide-seconds-input"),
        scaleMode: document.getElementById("scale-mode"),
        manualScaleRow: document.getElementById("manual-scale-row"),
        pixelScaleInput: document.getElementById("pixel-scale-input"),
        streamToggle: document.getElementById("stream-toggle"),
        snapshotBtn: document.getElementById("snapshot-btn"),
        status: document.getElementById("sim-status"),
        activeBrightness: document.getElementById("active-brightness"),
        activeBrightnessVal: document.getElementById("active-brightness-val"),
        inactiveBrightness: document.getElementById("inactive-brightness"),
        inactiveBrightnessVal: document.getElementById("inactive-brightness-val"),
        browseBtn: document.getElementById("browse-btn"),
        slideshowBtn: document.getElementById("slideshow-btn"),
        uploadArea: document.getElementById("upload-area"),
        fileUploadInput: document.getElementById("file-upload-input"),
        uploadStatus: document.getElementById("upload-status"),
        assetBrowser: document.getElementById("asset-browser"),
        browserPath: document.getElementById("browser-path"),
        browserList: document.getElementById("browser-list"),
        browserSectionHeader: document.querySelector('[data-section="browser"]'),
        browserSectionBody: document.getElementById("asset-browser"),
        mediaQuickBtns: document.getElementById("media-quick-btns"),
        bloomSlider: document.getElementById("bloom-slider"),
        bloomSliderVal: document.getElementById("bloom-slider-val")
    };

    let browserVisible = false;
    let currentBrowserPath = "";

    const backendClient = new BackendFrameClient({
        frameEndpoint: ENGINE_CONFIG.backendFrameEndpoint,
        modesEndpoint: ENGINE_CONFIG.backendModesEndpoint,
        healthEndpoint: ENGINE_CONFIG.backendHealthEndpoint,
        mode: ENGINE_CONFIG.backendDefaultMode,
        fps: ENGINE_CONFIG.backendDefaultFps,
        mediaPath: ENGINE_CONFIG.backendDefaultMediaPath,
        slideSeconds: ENGINE_CONFIG.backendDefaultSlideSeconds,
        width: ENGINE_CONFIG.defaultFrameWidth,
        height: ENGINE_CONFIG.defaultFrameHeight,
        onFrame: function onFrame(payload) {
            sim.loadFrameBuffer(payload.width, payload.height, payload.data);
            if (payload.activeMedia) {
                backendClient.setMediaPath(payload.activeMedia);
                if (ui.mediaPathInput) {
                    ui.mediaPathInput.value = payload.activeMedia;
                }
            }
            updateStatus("backend-stream");
        },
        onStatus: function onStatus(text) {
            updateStatus(text || "backend");
        }
    });

    function loadFrameBuffer(width, height, dataArray) {
        return sim.loadFrameBuffer(width, height, dataArray);
    }

    function testRender() {
        const width = ENGINE_CONFIG.defaultFrameWidth;
        const height = ENGINE_CONFIG.defaultFrameHeight;
        const data = createTestPattern(width, height);
        sim.loadFrameBuffer(width, height, data);
        updateStatus("local-test");
        return data;
    }

    function updateStatus(sourceLabel) {
        if (!ui.status) return;
        const stats = sim.getStats();
        const mode = backendClient.mode;
        const fps = backendClient.fps;
        const media = backendClient.mediaPath || "(none)";
        const slideSeconds = backendClient.slideSeconds;
        const source = sourceLabel || "ready";
        const activeLevel = Math.round((sim.config.activeLevel || 1) * 100);
        const inactiveLevel = Math.round((sim.config.inactiveLevel || 0.035) * 100);
        const bloomLevel = Math.round((sim.config.bloomIntensity || 0) * 100);

        ui.status.textContent =
            source + " | " + mode + " @ " + fps + "fps" +
            "\n" + stats.viewportWidth + "x" + stats.viewportHeight +
            "  pitch=" + stats.pixelScale +
            "  grid=" + stats.gridCols + "x" + stats.gridRows +
            "\nactive=" + activeLevel + "%  off=" + inactiveLevel + "%  bloom=" + bloomLevel + "%" +
            "\nmedia: " + media;
    }

    function setScaleMode(mode) {
        if (mode === "manual") {
            ui.manualScaleRow.style.display = "grid";
            const manualPitch = Number(ui.pixelScaleInput.value);
            sim.updateConfig({ autoPixelScale: false, pixelScale: manualPitch });
        } else {
            ui.manualScaleRow.style.display = "none";
            sim.updateConfig({ autoPixelScale: true, pixelScale: null });
        }
        updateStatus("scale-change");
    }

    function refreshFrameSizeFromRenderer() {
        const stats = sim.getStats();
        const density = Number(ENGINE_CONFIG.backendFrameDensity) || 0.78;
        const w = clampInt(stats.gridCols * density, ENGINE_CONFIG.backendMinFrameWidth, ENGINE_CONFIG.backendMaxFrameWidth, ENGINE_CONFIG.defaultFrameWidth);
        const h = clampInt(stats.gridRows * density, ENGINE_CONFIG.backendMinFrameHeight, ENGINE_CONFIG.backendMaxFrameHeight, ENGINE_CONFIG.defaultFrameHeight);
        backendClient.setFrameSize(w, h);
    }

    function togglePanel() {
        const isOpen = ui.panel.classList.toggle("open");
        ui.panelToggle.classList.toggle("open", isOpen);
        ui.panelToggle.innerHTML = isOpen ? "&#10005;" : "&#9776;";
    }

    function setMediaPath(path) {
        backendClient.setMediaPath(path);
        if (ui.mediaPathInput) {
            ui.mediaPathInput.value = path;
        }
        updateActiveQuickBtn(path);
        updateStatus("media-path");
    }

    function updateActiveQuickBtn(path) {
        if (!ui.mediaQuickBtns) return;
        const btns = ui.mediaQuickBtns.querySelectorAll(".quick-btn");
        for (let i = 0; i < btns.length; i++) {
            const btn = btns[i];
            if (btn.dataset.path === path) {
                btn.classList.add("active");
            } else {
                btn.classList.remove("active");
            }
        }
    }

    async function openBrowser(startPath) {
        browserVisible = true;
        if (ui.browserSectionHeader) ui.browserSectionHeader.style.display = "";
        if (ui.browserSectionBody) ui.browserSectionBody.style.display = "";
        currentBrowserPath = startPath || "";
        await loadBrowserContents(currentBrowserPath);
    }

    function closeBrowser() {
        browserVisible = false;
        if (ui.browserSectionHeader) ui.browserSectionHeader.style.display = "none";
        if (ui.browserSectionBody) ui.browserSectionBody.style.display = "none";
    }

    async function loadBrowserContents(path) {
        if (!ui.browserList) return;
        ui.browserList.innerHTML = '<div style="color:#555;padding:4px 0;">loading...</div>';
        try {
            const result = await backendClient.getAssets(path);
            if (!result || !result.ok) {
                ui.browserList.innerHTML = '<div style="color:#c66;">' + (result.error || "error") + '</div>';
                return;
            }
            ui.browserPath.textContent = result.path || "(root)";
            ui.browserList.innerHTML = "";

            if (result.path && result.path !== ".") {
                const backBtn = document.createElement("button");
                backBtn.className = "quick-btn";
                backBtn.textContent = ".. back";
                const parentPath = result.path.split("/").slice(0, -1).join("/");
                backBtn.addEventListener("click", function () {
                    loadBrowserContents(parentPath);
                });
                ui.browserList.appendChild(backBtn);
            }

            for (let i = 0; i < result.entries.length; i++) {
                const entry = result.entries[i];
                const btn = document.createElement("button");
                btn.className = "quick-btn";
                btn.textContent = (entry.type === "dir" ? "/ " : "") + entry.name;

                if (entry.type === "dir") {
                    btn.addEventListener("click", (function (p) {
                        return function () { loadBrowserContents(p); };
                    })(entry.path));
                } else {
                    btn.addEventListener("click", (function (p) {
                        return function () {
                            setMediaPath(p);
                            if (!backendClient.running) {
                                refreshFrameSizeFromRenderer();
                                backendClient.start();
                                if (ui.streamToggle) ui.streamToggle.textContent = "Stop Stream";
                            }
                            closeBrowser();
                        };
                    })(entry.path));
                }
                ui.browserList.appendChild(btn);
            }

            if (result.entries.length === 0) {
                ui.browserList.innerHTML = '<div style="color:#555;padding:4px 0;">(empty)</div>';
            }
        } catch (err) {
            ui.browserList.innerHTML = '<div style="color:#c66;">' + err.message + '</div>';
        }
    }

    async function handleUpload(file) {
        if (!ui.uploadStatus) return;
        ui.uploadStatus.textContent = "uploading " + file.name + "...";
        ui.uploadStatus.style.color = "#888";
        try {
            const result = await backendClient.uploadFile(file);
            if (result.ok) {
                ui.uploadStatus.textContent = "uploaded: " + result.filename;
                ui.uploadStatus.style.color = "#8c8";
                setMediaPath(result.path);
                refreshBrowserAfterUpload();
            } else {
                ui.uploadStatus.textContent = "error: " + (result.error || "unknown");
                ui.uploadStatus.style.color = "#c66";
            }
        } catch (err) {
            ui.uploadStatus.textContent = "error: " + err.message;
            ui.uploadStatus.style.color = "#c66";
        }
    }

    function refreshBrowserAfterUpload() {
        if (browserVisible) {
            loadBrowserContents(currentBrowserPath);
        }
    }

    async function initUiAndBackend() {
        ui.fpsInput.value = String(ENGINE_CONFIG.backendDefaultFps);
        ui.scaleMode.value = "auto";
        ui.pixelScaleInput.value = "8";
        if (ui.mediaPathInput) {
            ui.mediaPathInput.value = ENGINE_CONFIG.backendDefaultMediaPath || "";
        }
        if (ui.slideSecondsInput) {
            ui.slideSecondsInput.value = String(ENGINE_CONFIG.backendDefaultSlideSeconds || 3);
        }
        if (ui.activeBrightness) {
            ui.activeBrightness.value = "100";
            ui.activeBrightnessVal.textContent = "100%";
        }
        if (ui.inactiveBrightness) {
            ui.inactiveBrightness.value = "4";
            ui.inactiveBrightnessVal.textContent = "4%";
        }
        if (ui.bloomSlider) {
            ui.bloomSlider.value = "0";
            ui.bloomSliderVal.textContent = "0%";
        }

        setScaleMode("auto");
        refreshFrameSizeFromRenderer();

        try {
            await backendClient.getHealth();
            const modes = await backendClient.getModes();
            populateModes(modes);

            if (ENGINE_CONFIG.backendAutoStart) {
                backendClient.start();
                ui.streamToggle.textContent = "Stop Stream";
            } else {
                updateStatus("ready");
                testRender();
                ui.streamToggle.textContent = "Start Stream";
            }
        } catch (error) {
            populateModes([
                { id: "amoled-art", name: "AMOLED Art" },
                { id: "diagonal-scan", name: "Diagonal Scan" },
                { id: "ring-pulse", name: "Ring Pulse" },
                { id: "rgb-bars", name: "RGB Bars" },
                { id: "checker", name: "Checker Contrast" },
                { id: "media", name: "External Media" },
                { id: "slideshow", name: "Media Slideshow" }
            ]);
            testRender();
            ui.streamToggle.textContent = "Start Stream";
            updateStatus("backend-offline: " + error.message);
        }
    }

    function populateModes(modes) {
        if (!ui.modeSelect) return;
        ui.modeSelect.innerHTML = "";
        for (let i = 0; i < modes.length; i += 1) {
            const m = modes[i];
            const option = document.createElement("option");
            option.value = m.id;
            option.textContent = m.name || m.id;
            ui.modeSelect.appendChild(option);
        }
        let hasCurrent = false;
        for (let i = 0; i < modes.length; i += 1) {
            if (modes[i].id === backendClient.mode) {
                hasCurrent = true;
                break;
            }
        }
        if (!hasCurrent && modes.length > 0) {
            backendClient.setMode(modes[0].id);
        }
        ui.modeSelect.value = backendClient.mode;
    }

    function bindUiEvents() {
        // Panel toggle
        ui.panelToggle.addEventListener("click", togglePanel);

        // Section collapse/expand
        var headers = document.querySelectorAll(".section-header[data-section]");
        for (var i = 0; i < headers.length; i++) {
            headers[i].addEventListener("click", function () {
                var section = this.dataset.section;
                var body = document.querySelector('.section-body[data-section="' + section + '"]');
                if (body) {
                    this.classList.toggle("collapsed");
                    body.classList.toggle("collapsed");
                }
            });
        }

        // Mode
        ui.modeSelect.addEventListener("change", function () {
            backendClient.setMode(ui.modeSelect.value);
            updateStatus("mode-change");
        });

        // FPS
        ui.fpsInput.addEventListener("change", function () {
            backendClient.setFps(ui.fpsInput.value);
            updateStatus("fps-change");
        });

        // Media path
        ui.mediaPathInput.addEventListener("change", function () {
            setMediaPath(ui.mediaPathInput.value);
        });

        // Slide seconds
        ui.slideSecondsInput.addEventListener("change", function () {
            backendClient.setSlideSeconds(ui.slideSecondsInput.value);
            updateStatus("slide-seconds");
        });

        // Scale mode
        ui.scaleMode.addEventListener("change", function () {
            setScaleMode(ui.scaleMode.value);
            refreshFrameSizeFromRenderer();
        });

        // Manual pitch
        ui.pixelScaleInput.addEventListener("change", function () {
            if (ui.scaleMode.value !== "manual") return;
            setScaleMode("manual");
            refreshFrameSizeFromRenderer();
        });

        // Active brightness
        ui.activeBrightness.addEventListener("input", function () {
            const pct = Number(ui.activeBrightness.value);
            const level = pct / 100;
            sim.updateConfig({ activeLevel: level });
            ui.activeBrightnessVal.textContent = pct + "%";
            updateStatus("brightness");
        });

        // Inactive brightness
        ui.inactiveBrightness.addEventListener("input", function () {
            const pct = Number(ui.inactiveBrightness.value);
            const level = pct / 100;
            sim.updateConfig({ inactiveLevel: level });
            ui.inactiveBrightnessVal.textContent = pct + "%";
            updateStatus("brightness");
        });

        // Bloom
        ui.bloomSlider.addEventListener("input", function () {
            const pct = Number(ui.bloomSlider.value);
            const level = pct / 100;
            sim.updateConfig({ bloomIntensity: level });
            ui.bloomSliderVal.textContent = pct + "%";
            updateStatus("bloom");
        });

        // Quick media buttons
        var quickBtns = ui.mediaQuickBtns.querySelectorAll(".quick-btn");
        for (var q = 0; q < quickBtns.length; q++) {
            quickBtns[q].addEventListener("click", function () {
                setMediaPath(this.dataset.path);
                if (!backendClient.running) {
                    refreshFrameSizeFromRenderer();
                    backendClient.start();
                    ui.streamToggle.textContent = "Stop Stream";
                }
            });
        }

        // Browse button
        ui.browseBtn.addEventListener("click", function () {
            if (browserVisible) {
                closeBrowser();
            } else {
                openBrowser("assets");
            }
        });

        // Slideshow button
        ui.slideshowBtn.addEventListener("click", function () {
            var path = ui.mediaPathInput.value.trim() || "assets";
            backendClient.setMode("slideshow");
            if (ui.modeSelect) ui.modeSelect.value = "slideshow";
            setMediaPath(path);
            if (!backendClient.running) {
                refreshFrameSizeFromRenderer();
                backendClient.start();
                ui.streamToggle.textContent = "Stop Stream";
            }
            updateStatus("slideshow-set");
        });

        // Stream toggle
        ui.streamToggle.addEventListener("click", function () {
            if (backendClient.running) {
                backendClient.stop();
                ui.streamToggle.textContent = "Start Stream";
                updateStatus("stream-stopped");
                return;
            }
            refreshFrameSizeFromRenderer();
            backendClient.start();
            ui.streamToggle.textContent = "Stop Stream";
            updateStatus("stream-started");
        });

        // Snapshot
        ui.snapshotBtn.addEventListener("click", function () {
            backendClient.stop();
            ui.streamToggle.textContent = "Start Stream";
            testRender();
        });

        // Upload drag and drop
        ui.uploadArea.addEventListener("click", function () {
            ui.fileUploadInput.click();
        });

        ui.fileUploadInput.addEventListener("change", function () {
            if (ui.fileUploadInput.files && ui.fileUploadInput.files[0]) {
                handleUpload(ui.fileUploadInput.files[0]);
                ui.fileUploadInput.value = "";
            }
        });

        ui.uploadArea.addEventListener("dragover", function (e) {
            e.preventDefault();
            e.stopPropagation();
            this.classList.add("dragover");
        });

        ui.uploadArea.addEventListener("dragleave", function (e) {
            e.preventDefault();
            e.stopPropagation();
            this.classList.remove("dragover");
        });

        ui.uploadArea.addEventListener("drop", function (e) {
            e.preventDefault();
            e.stopPropagation();
            this.classList.remove("dragover");
            if (e.dataTransfer.files && e.dataTransfer.files[0]) {
                handleUpload(e.dataTransfer.files[0]);
            }
        });

        // Resize
        global.addEventListener("resize", function () {
            refreshFrameSizeFromRenderer();
            updateStatus("resize");
        });
    }

    function clampInt(value, min, max, fallback) {
        const n = Number(value);
        if (!Number.isFinite(n)) return fallback;
        const i = Math.round(n);
        if (i < min) return min;
        if (i > max) return max;
        return i;
    }

    // Public API
    global.loadFrameBuffer = loadFrameBuffer;
    global.testRender = testRender;
    global.amoledSim = {
        loadFrameBuffer: loadFrameBuffer,
        testRender: testRender,
        startStream: function startStream() {
            refreshFrameSizeFromRenderer();
            backendClient.start();
            if (ui.streamToggle) ui.streamToggle.textContent = "Stop Stream";
            updateStatus("stream-started");
        },
        stopStream: function stopStream() {
            backendClient.stop();
            if (ui.streamToggle) ui.streamToggle.textContent = "Start Stream";
            updateStatus("stream-stopped");
        },
        setMode: function setMode(mode) {
            backendClient.setMode(mode);
            if (ui.modeSelect) ui.modeSelect.value = mode;
            updateStatus("mode-change");
        },
        setMediaPath: function setMediaPath(path) {
            setMediaPath(path);
        },
        setSlideSeconds: function setSlideSeconds(seconds) {
            backendClient.setSlideSeconds(seconds);
            if (ui.slideSecondsInput) ui.slideSecondsInput.value = String(backendClient.slideSeconds);
            updateStatus("slide-seconds");
        },
        setFps: function setFps(fps) {
            backendClient.setFps(fps);
            if (ui.fpsInput) ui.fpsInput.value = String(backendClient.fps);
            updateStatus("fps-change");
        },
        setActiveBrightness: function setActiveBrightness(pct) {
            const level = Math.max(0, Math.min(100, pct)) / 100;
            sim.updateConfig({ activeLevel: level });
            if (ui.activeBrightness) {
                ui.activeBrightness.value = String(Math.round(level * 100));
                ui.activeBrightnessVal.textContent = Math.round(level * 100) + "%";
            }
            updateStatus("brightness");
        },
        setInactiveBrightness: function setInactiveBrightness(pct) {
            const level = Math.max(0, Math.min(50, pct)) / 100;
            sim.updateConfig({ inactiveLevel: level });
            if (ui.inactiveBrightness) {
                ui.inactiveBrightness.value = String(Math.round(level * 100));
                ui.inactiveBrightnessVal.textContent = Math.round(level * 100) + "%";
            }
            updateStatus("brightness");
        },
        setBloom: function setBloom(pct) {
            const level = Math.max(0, Math.min(100, pct)) / 100;
            sim.updateConfig({ bloomIntensity: level });
            if (ui.bloomSlider) {
                ui.bloomSlider.value = String(Math.round(level * 100));
                ui.bloomSliderVal.textContent = Math.round(level * 100) + "%";
            }
            updateStatus("bloom");
        },
        updateConfig: function updateConfig(cfg) {
            sim.updateConfig(cfg);
        },
        getStats: function getStats() {
            return sim.getStats();
        },
        resize: function resize() {
            sim.resize();
        },
        destroy: function destroy() {
            backendClient.stop();
            sim.destroy();
        }
    };

    bindUiEvents();
    initUiAndBackend();
})(window);

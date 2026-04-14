const { createApp } = Vue;

createApp({
    data() {
        return {
            loading: false,
            loadingFailures: false,
            loadingControls: false,
            stations: [],
            selectedStation: '',
            selectedOperator: '',
            selectedLanguage: '',
            wesList: [],
            wesSteps: {}, // { wes_no: [steps] }
            failures: [],
            controls: [],
            activeStep: null,
            activeFailure: null,
            controlPanelOpen: false,

            // Builder state
            builderOpen: false,
            builderStep: 1,
            loadingBuilder: false,
            builderStepData: {
                step: null,
                wes: null,
                stepDescription: ''
            },
            fmSuggestions: [],
            selectedFMs: [],
            causeSuggestionsMap: {}, // { fm_text: [suggestions] }
            causesMap: {}, // { fm_text: [{selected: '', customText: ''}] }
            controlsMap: {}, // { row_id: {prevention: [], detection: []} }
            builderRows: [], // Final rows: [{id, failure_mode, effect, cause, prevention, detection, severity, occurrence, detection_rating}]
        }
    },
    computed: {
        // Collect operators available across loaded WES list
        operatorIds() {
            const ops = new Set();
            this.wesList.forEach(w => {
                if(w.QPS_No) ops.add(w.QPS_No);
            });
            return Array.from(ops);
        }
    },
    mounted() {
        this.fetchStations();
    },
    methods: {
        async fetchStations() {
            this.loading = true;
            try {
                // Connecting to back-end endpoints
                const res = await apiFetch('/apqp/stations');
                const data = await res.json();
                this.stations = data;
            } catch (err) {
                console.error("Error fetching stations:", err);
                alert("Failed to load stations dataset.");
            } finally {
                this.loading = false;
            }
        },

        async fetchWES() {
            if (!this.selectedStation) {
                this.wesList = [];
                return;
            }
            this.loading = true;
            this.closePanels();
            
            let url = `/apqp/wes/${this.selectedStation}`;
            const params = [];
            if (this.selectedOperator) params.push(`operator=${this.selectedOperator}`);
            if (this.selectedLanguage) params.push(`language=${this.selectedLanguage}`);
            if (params.length) url += `?${params.join('&')}`;

            try {
                const res = await apiFetch(url);
                const data = await res.json();
                this.wesList = data;
                
                // Fetch steps for each WES
                this.wesSteps = {};
                for (const wes of this.wesList) {
                    this.fetchSteps(wes.WES_No);
                }
            } catch (err) {
                console.error("Error fetching WES:", err);
            } finally {
                this.loading = false;
            }
        },

        async fetchSteps(wes_no) {
            try {
                const res = await apiFetch(`/apqp/steps/${wes_no}`);
                const data = await res.json();
                this.wesSteps[wes_no] = data;
            } catch (err) {
                console.error(`Error fetching steps for ${wes_no}:`, err);
            }
        },

        async viewFailureModes(step) {
            this.activeStep = step;
            this.failurePanelOpen = true;
            this.controlPanelOpen = false; // Close control panel
            this.loadingFailures = true;
            try {
                const res = await apiFetch(`/apqp/failure-modes/${step.gspas_No}`);
                const data = await res.json();
                this.failures = data;
            } catch (err) {
                console.error("Error fetching failure modes:", err);
                alert("Could not load PFMEA details.");
            } finally {
                this.loadingFailures = false;
            }
        },

        async viewControls(failure) {
            this.activeFailure = failure;
            this.controlPanelOpen = true;
            this.loadingControls = true;
            try {
                const res = await apiFetch(`/apqp/controls/${failure.PFMEA_ID}`);
                const data = await res.json();
                this.controls = data;
            } catch (err) {
                console.error("Error fetching controls:", err);
                alert("Could not load Control Plan details.");
            } finally {
                this.loadingControls = false;
            }
        },

        closePanels() {
            this.failurePanelOpen = false;
            this.controlPanelOpen = false;
        },

        printPanel() {
            window.print();
        },

        // ==================== PFMEA BUILDER METHODS ====================
        openBuilder(step, wes) {
            this.builderStepData = {
                step: step,
                wes: wes,
                stepDescription: step.Description
            };
            this.builderOpen = true;
            this.builderStep = 1;
            this.fmSuggestions = [];
            this.selectedFMs = [];
            this.causesMap = {};
            this.causeSuggestionsMap = {};
            this.controlsMap = {};
            this.builderRows = [];
        },

        closeBuilder() {
            if (this.builderStep > 1 && !this.loadingBuilder) {
                if(!confirm("Are you sure? Progress will be lost.")) return;
            }
            this.builderOpen = false;
        },

        prevStep() {
            if (this.builderStep > 1) this.builderStep--;
        },

        async nextStep() {
            if (this.builderStep === 1) {
                // Initialize causes for selected FMs
                this.selectedFMs.forEach(fm => {
                    if (!this.causesMap[fm.failure_mode]) {
                        this.causesMap[fm.failure_mode] = [{ selected: '', customText: '' }];
                    }
                });
                this.builderStep = 2;
            } 
            else if (this.builderStep === 2) {
                // Build rows for Step 3
                this.builderRows = [];
                this.selectedFMs.forEach(fm => {
                    const causes = this.causesMap[fm.failure_mode] || [];
                    causes.forEach((c, idx) => {
                        const causeText = c.selected === 'custom' ? c.customText : c.selected;
                        if (causeText) {
                            this.builderRows.push({
                                id: `${fm.failure_mode}_${idx}`,
                                failure_mode: fm.failure_mode,
                                effect: fm.effect,
                                cause: causeText,
                                prevention: '',
                                customPrevention: '',
                                detection: '',
                                customDetection: '',
                                severity: 5,
                                occurrence: 5,
                                detection_rating: 5
                            });
                        }
                    });
                });
                this.builderStep = 3;
            }
            else if (this.builderStep === 3) {
                this.builderStep = 4;
            }
        },

        async generateFMs() {
            this.loadingBuilder = true;
            try {
                const res = await apiFetch('/apqp/builder/suggest-failure-modes', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        element_text: this.builderStepData.stepDescription,
                        station_name: this.selectedStation,
                        tools: [this.builderStepData.step.Tool].filter(t => t)
                    })
                });
                const data = await res.json();
                this.fmSuggestions = data.suggestions || [];
            } catch (err) {
                console.error("FM Gen Error:", err);
            } finally {
                this.loadingBuilder = false;
            }
        },

        toggleSelectFM(fm) {
            const idx = this.selectedFMs.findIndex(f => f.failure_mode === fm.failure_mode);
            if (idx > -1) this.selectedFMs.splice(idx, 1);
            else this.selectedFMs.push(fm);
        },

        isSelectedFM(fm) {
            return this.selectedFMs.some(f => f.failure_mode === fm.failure_mode);
        },

        async generateCauses(fm) {
            this.loadingBuilder = true;
            try {
                const res = await apiFetch('/apqp/builder/suggest-causes', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        element_text: this.builderStepData.stepDescription,
                        failure_mode: fm.failure_mode
                    })
                });
                const data = await res.json();
                this.causeSuggestionsMap[fm.failure_mode] = data.suggestions || [];
                
                // Auto-select first suggestion for the first row if empty
                if (this.causesMap[fm.failure_mode][0].selected === '' && data.suggestions.length) {
                    this.causesMap[fm.failure_mode][0].selected = data.suggestions[0].cause;
                }
            } catch (err) {
                console.error("Cause Gen Error:", err);
            } finally {
                this.loadingBuilder = false;
            }
        },

        addCauseRow(fm) {
            this.causesMap[fm.failure_mode].push({ selected: '', customText: '' });
        },

        removeCauseRow(fm, idx) {
            if (this.causesMap[fm.failure_mode].length > 1) {
                this.causesMap[fm.failure_mode].splice(idx, 1);
            }
        },

        async generateControls(row) {
            this.loadingBuilder = true;
            try {
                const res = await apiFetch('/apqp/builder/suggest-controls', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        element_text: this.builderStepData.stepDescription,
                        failure_mode: row.failure_mode,
                        cause: row.cause
                    })
                });
                const data = await res.json();
                this.controlsMap[row.id] = data;
                
                // Auto-select first suggestions
                if (data.prevention?.length) row.prevention = data.prevention[0];
                if (data.detection?.length) row.detection = data.detection[0];
            } catch (err) {
                console.error("Control Gen Error:", err);
            } finally {
                this.loadingBuilder = false;
            }
        },

        async saveFullPFMEA() {
            this.loadingBuilder = true;
            try {
                const rowsToSave = this.builderRows.map(r => ({
                    failure_mode: r.failure_mode,
                    effect: r.effect,
                    cause: r.cause,
                    prevention: r.prevention === 'custom' ? r.customPrevention : r.prevention,
                    detection: r.detection === 'custom' ? r.customDetection : r.detection,
                    severity: r.severity,
                    occurrence: r.occurrence,
                    detection_rating: r.detection_rating,
                    rpn: r.severity * r.occurrence * r.detection_rating
                }));

                const res = await apiFetch('/apqp/builder/save', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        element_id: this.builderStepData.step.gspas_No,
                        wes_number: this.builderStepData.wes.WES_No,
                        rows: rowsToSave
                    })
                });
                
                if (res.ok) {
                    alert("PFMEA and Control Plan saved successfully!");
                    this.builderOpen = false;
                    // Refresh failures if they were open
                    if (this.activeStep && this.activeStep.gspas_No === this.builderStepData.step.gspas_No) {
                        this.viewFailureModes(this.activeStep);
                    }
                } else {
                    const err = await res.json();
                    alert("Error saving: " + err.detail);
                }
            } catch (err) {
                console.error("Save Error:", err);
                alert("Critical error saving PFMEA.");
            } finally {
                this.loadingBuilder = false;
            }
        }
    },
    computed: {
        canProceed() {
            if (this.builderStep === 1) return this.selectedFMs.length > 0;
            if (this.builderStep === 2) {
                // Check if all selected FMs have at least one cause selected/entered
                return this.selectedFMs.every(fm => {
                    const causes = this.causesMap[fm.failure_mode] || [];
                    return causes.some(c => (c.selected && c.selected !== 'custom') || (c.selected === 'custom' && c.customText));
                });
            }
            if (this.builderStep === 3) {
                // Check if all rows have prevention and detection
                return this.builderRows.every(r => 
                    ((r.prevention && r.prevention !== 'custom') || (r.prevention === 'custom' && r.customPrevention)) &&
                    ((r.detection && r.detection !== 'custom') || (r.detection === 'custom' && r.customDetection))
                );
            }
            return true;
        },
        // Collect operators available across loaded WES list
        operatorIds() {
            const ops = new Set();
            this.wesList.forEach(w => {
                if(w.QPS_No) ops.add(w.QPS_No);
            });
            return Array.from(ops);
        }
    }
}).mount('#app');


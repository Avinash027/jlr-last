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
            failurePanelOpen: false,
            controlPanelOpen: false,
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
                const res = await fetch('/apqp/stations');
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
                const res = await fetch(url);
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
                const res = await fetch(`/apqp/steps/${wes_no}`);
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
                const res = await fetch(`/apqp/failure-modes/${step.GSPAS_No}`);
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
                const res = await fetch(`/apqp/controls/${failure.PFMEA_ID}`);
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

        getRpnClass(rpn) {
            const val = parseInt(rpn);
            if (val >= 150) return 'rpn-danger';
            if (val >= 50) return 'rpn-warning';
            return 'rpn-safe';
        },

        printPanel() {
            window.print();
        }
    }
}).mount('#app');

<template>
    <div
        v-if="info && info.available"
        class="escr-training-settings"
    >
        <h2
            id="escr-settings-title"
            class="escr-settings-title"
        >
            Settings
        </h2>
        <div
            class="escr-form-field"
            role="group"
            aria-labelledby="escr-settings-title"
        >
            <div class="escr-settings-mode">
                <button
                    v-for="m in modes"
                    :key="m.value"
                    type="button"
                    :class="{ active: mode === m.value }"
                    :aria-pressed="mode === m.value ? 'true' : 'false'"
                    :disabled="disabled"
                    @click="pickMode(m.value)"
                >
                    {{ m.label }}
                </button>
            </div>
            <p class="escr-train-hint">
                {{ summary }}
            </p>
        </div>

        <!-- every setting, in groups; empty fields keep the default shown in
             them. In each group the larger controls come first. -->
        <div
            v-if="mode === 'custom'"
            class="escr-settings-groups"
        >
            <fieldset
                v-if="isRecognition && !hasBaseModel"
                class="escr-settings-group"
            >
                <legend>Architecture</legend>
                <div class="escr-settings-grid">
                    <label class="escr-setting escr-setting--wide">
                        <span class="sr-only">Architecture</span>
                        <select
                            v-model="fields.architecture"
                            aria-describedby="escr-help-architecture"
                            :disabled="disabled"
                        >
                            <option value="">VGSL (kraken's classic)</option>
                            <option value="ppocrv6">PP-OCRv6</option>
                        </select>
                        <small
                            id="escr-help-architecture"
                            class="escr-setting-help"
                        >
                            {{ help.architecture }}
                        </small>
                    </label>
                    <label
                        v-if="fields.architecture === 'ppocrv6'"
                        class="escr-setting escr-setting--wide"
                    >
                        <span>Model size</span>
                        <select
                            v-model="fields.variant"
                            aria-describedby="escr-help-variant"
                            :disabled="disabled"
                        >
                            <option value="">Default (small)</option>
                            <option value="tiny">Tiny</option>
                            <option value="small">Small</option>
                            <option value="medium">Medium</option>
                        </select>
                        <small
                            id="escr-help-variant"
                            class="escr-setting-help"
                        >
                            {{ help.variant }}
                        </small>
                    </label>
                </div>
            </fieldset>

            <fieldset class="escr-settings-group">
                <legend>Optimization</legend>
                <div class="escr-settings-grid">
                    <label class="escr-setting escr-setting--wide">
                        <span>Schedule</span>
                        <select
                            v-model="fields.schedule"
                            aria-describedby="escr-help-schedule"
                            :disabled="disabled"
                        >
                            <option value="">
                                {{ defaultLabel(scheduleLabel(defaults.schedule)) }}
                            </option>
                            <option
                                v-for="sched in schedules"
                                :key="sched"
                                :value="sched"
                            >
                                {{ scheduleLabel(sched) }}
                            </option>
                        </select>
                        <small
                            id="escr-help-schedule"
                            class="escr-setting-help"
                        >
                            {{ help.schedule }}
                        </small>
                    </label>
                    <label class="escr-setting escr-setting--wide">
                        <span>Learning rate</span>
                        <select
                            v-model="fields.lratePreset"
                            aria-describedby="escr-help-lrate"
                            :disabled="disabled"
                        >
                            <option value="">{{ defaultLabel(rateLabel(defaults.lrate)) }}</option>
                            <option
                                v-for="rate in learningRates"
                                :key="rate"
                                :value="rate"
                            >
                                {{ rateLabel(rate) }}
                            </option>
                            <option value="custom">Custom…</option>
                        </select>
                        <small
                            id="escr-help-lrate"
                            class="escr-setting-help"
                        >
                            {{ help.lrate }}
                        </small>
                    </label>
                    <label
                        v-if="!ignored.includes('warmup')"
                        class="escr-setting"
                    >
                        <span>Warmup (steps)</span>
                        <input
                            v-model="fields.warmup"
                            type="number"
                            min="0"
                            aria-describedby="escr-help-warmup"
                            :placeholder="placeholder('warmup')"
                            :disabled="disabled"
                        >
                        <small
                            id="escr-help-warmup"
                            class="escr-setting-help"
                        >
                            {{ help.warmup }}
                        </small>
                    </label>
                    <label
                        v-if="isRecognition"
                        class="escr-setting"
                    >
                        <span>Batch size</span>
                        <input
                            v-model="fields.batch_size"
                            type="number"
                            min="1"
                            :max="batchSizeLimit"
                            aria-describedby="escr-help-batch_size"
                            :placeholder="placeholder('batch_size')"
                            :disabled="disabled"
                            :class="{ invalid: invalid.includes('batch_size') }"
                        >
                        <small
                            id="escr-help-batch_size"
                            class="escr-setting-help"
                        >
                            {{ help.batch_size }}
                        </small>
                    </label>
                    <label class="escr-setting">
                        <span>Gradient clipping</span>
                        <input
                            v-model="fields.gradient_clip_val"
                            type="number"
                            min="0"
                            step="any"
                            placeholder="Off"
                            aria-describedby="escr-help-gradient_clip_val"
                            :class="{ invalid: invalid.includes('gradient_clip_val') }"
                            :disabled="disabled"
                        >
                        <small
                            id="escr-help-gradient_clip_val"
                            class="escr-setting-help"
                        >
                            {{ help.gradient_clip_val }}
                        </small>
                    </label>
                    <label
                        v-if="fields.lratePreset === 'custom'"
                        class="escr-setting escr-setting--wide"
                    >
                        <span>Custom rate</span>
                        <input
                            v-model.trim="fields.lrate"
                            type="text"
                            inputmode="decimal"
                            placeholder="e.g. 3e-4 or 0.0003"
                            :class="{ invalid: invalid.includes('lrate') }"
                            :disabled="disabled"
                        >
                    </label>
                    <label
                        v-for="p in scheduleParams"
                        :key="p.key"
                        class="escr-setting"
                    >
                        <span>{{ p.label }}</span>
                        <input
                            v-model.trim="fields[p.key]"
                            type="text"
                            inputmode="decimal"
                            :aria-describedby="`escr-help-${p.key}`"
                            :placeholder="placeholder(p.key)"
                            :class="{ invalid: invalid.includes(p.key) }"
                            :disabled="disabled"
                        >
                        <small
                            :id="`escr-help-${p.key}`"
                            class="escr-setting-help"
                        >
                            {{ p.help }}
                        </small>
                    </label>
                </div>
            </fieldset>

            <fieldset class="escr-settings-group">
                <legend>Length</legend>
                <div class="escr-settings-grid">
                    <label class="escr-setting">
                        <span>Max epochs</span>
                        <input
                            v-model="fields.epochs"
                            type="number"
                            min="1"
                            aria-describedby="escr-help-epochs"
                            :placeholder="placeholder('epochs')"
                            :disabled="disabled"
                        >
                        <small
                            id="escr-help-epochs"
                            class="escr-setting-help"
                        >
                            {{ help.epochs }}
                        </small>
                    </label>
                    <label class="escr-setting">
                        <span>Min epochs</span>
                        <input
                            v-model="fields.min_epochs"
                            type="number"
                            min="0"
                            aria-describedby="escr-help-min_epochs"
                            :placeholder="placeholder('min_epochs')"
                            :disabled="disabled"
                        >
                        <small
                            id="escr-help-min_epochs"
                            class="escr-setting-help"
                        >
                            {{ help.min_epochs }}
                        </small>
                    </label>
                    <!-- named like the fields, so its box lines up with Patience beside it -->
                    <div class="escr-setting">
                        <span id="escr-stop-early">Stop early</span>
                        <label class="escr-setting--check">
                            <input
                                type="checkbox"
                                :checked="stopEarly"
                                aria-labelledby="escr-stop-early escr-stop-early-when"
                                aria-describedby="escr-help-stopEarly"
                                :disabled="disabled"
                                @change="fields.stopEarly = $event.target.checked"
                            >
                            <span id="escr-stop-early-when">When it stops improving</span>
                        </label>
                        <small
                            id="escr-help-stopEarly"
                            class="escr-setting-help"
                        >
                            {{ help.stopEarly }}
                        </small>
                    </div>
                    <label class="escr-setting">
                        <span>Patience (epochs)</span>
                        <input
                            v-model="fields.lag"
                            type="number"
                            min="1"
                            aria-describedby="escr-help-lag"
                            :placeholder="placeholder('lag')"
                            :disabled="disabled || !stopEarly"
                        >
                        <small
                            id="escr-help-lag"
                            class="escr-setting-help"
                        >
                            {{ help.lag }}
                        </small>
                    </label>
                </div>
            </fieldset>

            <fieldset class="escr-settings-group">
                <legend>Data</legend>
                <div class="escr-settings-grid">
                    <label
                        v-if="isRecognition"
                        class="escr-setting escr-setting--wide"
                    >
                        <span>Unicode normalization</span>
                        <select
                            v-model="fields.normalization"
                            aria-describedby="escr-help-normalization"
                            :disabled="disabled"
                        >
                            <option value="">None</option>
                            <option
                                v-for="n in info.choices.normalization"
                                :key="n"
                                :value="n"
                            >
                                {{ n }}
                            </option>
                        </select>
                        <small
                            id="escr-help-normalization"
                            class="escr-setting-help"
                        >
                            {{ help.normalization }}
                        </small>
                    </label>
                    <div class="escr-setting escr-setting--wide">
                        <label class="escr-setting--check">
                            <input
                                v-model="fields.augment"
                                type="checkbox"
                                aria-describedby="escr-help-augment"
                                :disabled="disabled"
                            >
                            <span>Augment images</span>
                        </label>
                        <small
                            id="escr-help-augment"
                            class="escr-setting-help"
                        >
                            {{ help.augment }}
                        </small>
                    </div>
                </div>
            </fieldset>

            <fieldset class="escr-settings-group">
                <legend>Validation</legend>
                <div class="escr-settings-grid">
                    <label
                        v-if="isRecognition || collections.length"
                        class="escr-setting escr-setting--wide"
                    >
                        <span>Validate on</span>
                        <select
                            v-model="fields.validation"
                            :disabled="disabled"
                        >
                            <option value="">Whole images, never trained on</option>
                            <option
                                v-if="collections.length"
                                value="collection"
                            >
                                Another collection
                            </option>
                            <option
                                v-if="isRecognition"
                                value="lines"
                            >
                                Random lines from every image
                            </option>
                        </select>
                    </label>
                    <label
                        v-if="validationMode === 'collection'"
                        class="escr-setting escr-setting--wide"
                    >
                        <span>Collection</span>
                        <select
                            v-model="fields.validation_collection"
                            :disabled="disabled"
                        >
                            <option
                                value=""
                                disabled
                            >
                                Pick a collection
                            </option>
                            <option
                                v-for="c in collections"
                                :key="c.id"
                                :value="String(c.id)"
                            >
                                {{ c.name }}
                            </option>
                        </select>
                    </label>
                    <template v-if="holdsOutImages">
                        <label class="escr-setting">
                            <span>Images held out</span>
                            <input
                                v-model="fields.validation_pages"
                                type="number"
                                min="1"
                                placeholder="1 in 10"
                                :disabled="disabled"
                            >
                        </label>
                        <label class="escr-setting">
                            <span>Taken from</span>
                            <select
                                v-model="fields.validation_spread"
                                :disabled="disabled"
                            >
                                <option value="">Start, middle and end</option>
                                <option value="even">Spread evenly</option>
                                <option value="random">Random</option>
                            </select>
                        </label>
                    </template>
                </div>
            </fieldset>

            <fieldset
                v-if="onGpu"
                class="escr-settings-group"
            >
                <legend>GPU</legend>
                <div class="escr-settings-grid">
                    <label class="escr-setting escr-setting--wide">
                        <span>Precision</span>
                        <select
                            v-model="fields.precision"
                            aria-describedby="escr-help-precision"
                            :disabled="disabled"
                        >
                            <option value="">
                                Default ({{ precisionLabel(remotePrecision) }})
                            </option>
                            <option
                                v-for="p in precisions"
                                :key="p"
                                :value="p"
                            >
                                {{ precisionLabel(p) }}
                            </option>
                        </select>
                        <small
                            id="escr-help-precision"
                            class="escr-setting-help"
                        >
                            {{ help.precision }}
                        </small>
                    </label>
                </div>
            </fieldset>

            <fieldset class="escr-settings-group">
                <legend>Advanced</legend>
                <div class="escr-settings-grid">
                    <label class="escr-setting escr-setting--wide">
                        <span>Other kraken settings</span>
                        <textarea
                            v-model="fields.extra"
                            rows="3"
                            spellcheck="false"
                            placeholder="--sched-patience 10"
                            aria-describedby="escr-help-extra"
                            :disabled="disabled"
                        />
                        <small
                            id="escr-help-extra"
                            class="escr-setting-help"
                        >
                            {{ help.extra }}
                        </small>
                    </label>
                    <label
                        v-if="canFreeze"
                        class="escr-setting escr-setting--wide"
                    >
                        <span>Train only the last layer first (steps)</span>
                        <input
                            v-model="fields.freeze_backbone"
                            type="number"
                            min="0"
                            placeholder="0, train every layer"
                            aria-describedby="escr-help-freeze_backbone"
                            :disabled="disabled"
                        >
                        <small
                            id="escr-help-freeze_backbone"
                            class="escr-setting-help"
                        >
                            {{ help.freeze_backbone }}
                        </small>
                    </label>
                </div>
            </fieldset>
        </div>

        <ul
            v-if="errorList.length"
            class="escr-settings-errors"
            role="alert"
        >
            <li
                v-for="e in errorList"
                :key="e"
            >
                {{ e }}
            </li>
        </ul>
    </div>
</template>

<script>
import { retrieveBaseModelTraining, retrieveTrainingInfo } from "../../../src/api/customTraining";
import "./TrainingSettings.css";

const SCHEDULE_LABELS = {
    constant: "Constant",
    cosine: "Cosine",
    reduceonplateau: "Reduce on plateau",
    "1cycle": "One cycle",
    exponential: "Exponential",
    step: "Step",
};
// the settings each schedule uses
const SCHEDULE_PARAMS = {
    reduceonplateau: [
        {
            key: "rop_patience",
            label: "Reduce after (epochs)",
            help: "Lowers the learning rate after this many epochs without a clear improvement "
                + "(for recognition: a tenth fewer errors).",
        },
        {
            key: "rop_factor",
            label: "Reduce by factor",
            help: "The rate is multiplied by this each time: "
                + "0.3 makes it about three times smaller.",
        },
    ],
    step: [
        {
            key: "step_size",
            label: "Step every (epochs)",
            help: "Lowers the learning rate every this many epochs.",
        },
        {
            key: "gamma",
            label: "Decay factor",
            help: "The rate is multiplied by this each time: 0.5 halves it.",
        },
    ],
    exponential: [{
        key: "gamma",
        label: "Decay factor",
        help: "The rate is multiplied by this after every epoch: 0.1 makes it ten times "
            + "smaller each time, 0.95 lowers it slowly.",
    }],
    cosine: [
        {
            key: "cos_t_max",
            label: "Reach the end at (epoch)",
            help: "The epoch by which the rate has gently fallen to its lowest; if training "
                + "goes on, it rises again.",
        },
        {
            key: "cos_min_lr",
            label: "Final learning rate",
            help: "The lowest the rate falls to.",
        },
    ],
};
const ARCHITECTURE_LABELS = {
    vgsl: "VGSL", ppocrv6: "PP-OCRv6", blla: "BLLA", dfine: "D-FINE",
};
// what each setting does, in a sentence, for people who don't train models every day
const HELP = {
    architecture: "The kind of model built from scratch: VGSL is kraken's tried and tested one, "
        + "PP-OCRv6 a newer one worth trying with many transcribed lines.",
    variant: "A bigger model can learn more, but needs more lines and more time to train.",
    schedule: "Whether the learning rate stays the same or is lowered as the model improves, "
        + "to settle on the details.",
    lrate: "How big a step the model takes each time it learns: fast learns sooner but may "
        + "overshoot, careful suits fine-tuning a base model.",
    warmup: "Starts with a smaller learning rate for this many steps, which steadies the "
        + "first moments of training.",
    batch_size: "How many lines the model reads before each learning step: more is faster "
        + "but needs more memory.",
    gradient_clip_val: "Stops a few unusual lines from pulling the model too far; leave empty "
        + "unless training becomes unstable (ketos uses 1).",
    epochs: "An epoch is one pass through all the training lines; training ends after this "
        + "many at most.",
    min_epochs: "Trains at least this many epochs, even when it stops improving.",
    stopEarly: "Keeps the best version it reached.",
    lag: "How many epochs without improvement to wait before stopping.",
    normalization: "Writes characters that look alike the same way (é as one character, or as e "
        + "and an accent); NFC suits most transcriptions.",
    augment: "Also shows the model slightly altered copies of the lines (blurred, stretched, "
        + "darker), so it copes better with new pages; trains slower.",
    precision: "How finely the GPU calculates: bf16 is faster and lighter for PP-OCR, but "
        + "slows VGSL models down; 32-bit is the safe choice.",
    extra: "For experts: any other kraken setting, as ketos options or name = value lines.",
    freeze_backbone: "Trains only the base model's last layer for this many steps first, so "
        + "it learns new characters without forgetting what it knows.",
};
// a learning rate's pace, from fast to careful
const RATE_PACES = [
    [5e-3, "very fast"], [1e-3, "fast"], [3e-4, "medium"], [1e-4, "careful"], [0, "very careful"],
];
const PRECISION_LABELS = { "32": "32-bit", "bf16-mixed": "bf16", "16-mixed": "16-bit mixed" };
// "Faster": fewer epochs and an earlier stop, for servers without a GPU
const FASTER = {
    recognition: { epochs: 30, lag: 5 },
    segmentation: { epochs: 20, lag: 5 },
};
// common learning rates, from fast to careful (fine-tuning)
const LEARNING_RATES = ["1e-2", "5e-3", "1e-3", "5e-4", "3e-4", "2e-4", "1e-4", "5e-5", "1e-5"];
const NUMBER_FIELDS = [
    "epochs", "min_epochs", "lag", "lrate", "warmup", "gradient_clip_val", "freeze_backbone",
    "batch_size",
    "rop_patience", "rop_factor", "step_size", "gamma", "cos_t_max", "cos_min_lr",
    "validation_pages",
];

export default {
    name: "EscrTrainingSettings",
    props: {
        /**
         * Options as sent to the API: empty for kraken's defaults
         */
        value: {
            type: Object,
            default: () => ({}),
        },
        /**
         * "recognizer" or "segmenter"
         */
        modelType: {
            type: String,
            required: true,
        },
        /**
         * The base model picked (fine-tuning), whose architecture sets the defaults
         */
        baseModel: {
            type: [Number, String],
            default: null,
        },
        disabled: {
            type: Boolean,
            default: false,
        },
        /**
         * The server's complaints about the options, by setting
         */
        errors: {
            type: Object,
            default: () => ({}),
        },
        /**
         * Whether this training runs on a rented GPU rather than the server
         */
        onGpu: {
            type: Boolean,
            default: false,
        },
        /**
         * The user's other collections, to validate on one: [{id, name}]
         */
        collections: {
            type: Array,
            default: () => [],
        },
    },
    data() {
        return {
            info: null,
            // the base model's {architectures, defaults}; null until read
            base: null,
            baseFailed: false,
            mode: "default",
            // "faster" was picked for the user because the server has no GPU
            autoFaster: false,
            fields: {
                epochs: "",
                min_epochs: "",
                // null: as the trained architecture does by default
                stopEarly: null,
                lag: "",
                lrate: "",
                lratePreset: "",
                warmup: "",
                gradient_clip_val: "",
                schedule: "",
                rop_patience: "",
                rop_factor: "",
                step_size: "",
                gamma: "",
                cos_t_max: "",
                cos_min_lr: "",
                freeze_backbone: "",
                batch_size: "",
                architecture: "",
                variant: "",
                augment: false,
                normalization: "",
                precision: "",
                validation: "",
                validation_collection: "",
                validation_pages: "",
                validation_spread: "",
                extra: "",
            },
        };
    },
    computed: {
        isRecognition() {
            return this.modelType !== "segmenter";
        },
        hasBaseModel() {
            return !!this.baseModel;
        },
        /**
         * Only VGSL recognition models can train their last layer alone
         */
        canFreeze() {
            return this.isRecognition && !!this.base && this.base.architectures[0] === "vgsl";
        },
        job() {
            return this.isRecognition ? "recognition" : "segmentation";
        },
        learningRates() {
            return LEARNING_RATES;
        },
        help() {
            return HELP;
        },
        precisions() {
            return this.info?.choices?.precision || [];
        },
        /**
         * What a training on RunPod trains at, unless it chooses
         */
        remotePrecision() {
            return this.info?.remote?.precision || "32";
        },
        /**
         * The largest batch size this server lets a training choose
         */
        batchSizeLimit() {
            return this.info?.limits?.batch_size || null;
        },
        /**
         * Typed numbers that aren't numbers ("5e-", "abc")
         */
        invalid() {
            return NUMBER_FIELDS.filter((key) => {
                const value = this.fields[key];
                return value !== "" && value !== null && !Number.isFinite(Number(value));
            });
        },
        modes() {
            return [
                { label: "Default", value: "default" },
                { label: "Faster", value: "faster" },
                { label: "Custom", value: "custom" },
            ];
        },
        /**
         * What a training without options uses, for the architecture trained;
         * empty while a base model's isn't known
         */
        defaults() {
            if (!this.info) return {};
            if (this.hasBaseModel) return this.base ? this.base.defaults : {};
            if (!this.isRecognition) return this.info.defaults.segmentation.blla;
            // an architecture is only picked in Custom
            const arch = (this.mode === "custom" && this.fields.architecture) || "vgsl";
            const { variants, ...defaults } = this.info.defaults.recognition[arch];
            const variant = this.fields.variant || this.parseExtra(this.fields.extra).variant;
            return (variants && variants[variant]) || defaults;
        },
        stopEarly() {
            return this.fields.stopEarly ?? this.defaults.quit === "early";
        },
        optimizer() {
            return this.parseExtra(this.fields.extra).optimizer || this.defaults.optimizer;
        },
        schedule() {
            return this.fields.schedule || this.defaults.schedule;
        },
        /**
         * The settings this optimizer doesn't read with this schedule
         */
        ignored() {
            const byOptimizer = this.info?.choices?.optimizer_ignores || {};
            return byOptimizer[this.optimizer]?.[this.schedule] || [];
        },
        /**
         * "" (whole images held out), "collection" or "lines" (recognition only)
         */
        validationMode() {
            const mode = this.fields.validation;
            if (mode === "lines" && !this.isRecognition) return "";
            if (mode === "collection" && !this.collections.length) return "";
            return mode;
        },
        holdsOutImages() {
            return this.validationMode === "";
        },
        /**
         * The schedules the optimizer trains with: PP-OCR's default one has few
         */
        schedules() {
            const { schedule = [], optimizer_schedules: limited = {} } = this.info?.choices || {};
            return limited[this.optimizer] || schedule;
        },
        scheduleParams() {
            return (SCHEDULE_PARAMS[this.schedule] || [])
                .filter((p) => !this.ignored.includes(p.key));
        },
        /**
         * The options for the API: only what differs from the defaults
         */
        options() {
            if (this.mode === "default") return {};
            if (this.mode === "faster") {
                const options = { ...FASTER[this.job] };
                // PP-OCR's schedule is made for a fixed number of epochs
                if (this.defaults.quit !== "early") delete options.lag;
                // fine-tuning: train the new last layer alone for a while
                if (this.canFreeze) options.freeze_backbone = 1000;
                return options;
            }
            const f = this.fields;
            const options = {};
            const usable = new Set([
                "epochs", "min_epochs", "gradient_clip_val",
                ...this.scheduleParams.map((p) => p.key),
            ]);
            if (!this.ignored.includes("warmup")) usable.add("warmup");
            if (this.stopEarly) usable.add("lag");
            if (this.canFreeze) usable.add("freeze_backbone");
            if (this.isRecognition) usable.add("batch_size");
            if (this.holdsOutImages) usable.add("validation_pages");
            NUMBER_FIELDS.forEach((key) => {
                const value = Number(f[key]);
                if (usable.has(key) && f[key] !== "" && f[key] !== null && Number.isFinite(value)) {
                    options[key] = value;
                }
            });
            // the learning rate: a common one, or a typed one
            delete options.lrate;
            if (f.lratePreset === "custom") {
                const rate = Number(f.lrate);
                if (f.lrate !== "" && Number.isFinite(rate)) options.lrate = rate;
            } else if (f.lratePreset) {
                options.lrate = Number(f.lratePreset);
            }
            if (f.stopEarly !== null) options.quit = f.stopEarly ? "early" : "fixed";
            if (f.schedule) options.schedule = f.schedule;
            if (f.augment) options.augment = true;
            if (this.isRecognition && f.normalization) options.normalization = f.normalization;
            if (this.validationMode === "lines") options.validation = "lines";
            else if (this.validationMode === "collection") {
                // none picked yet: the server asks for one
                options.validation = "collection";
                if (f.validation_collection) {
                    options.validation_collection = Number(f.validation_collection);
                }
            } else if (f.validation_spread) options.validation_spread = f.validation_spread;
            if (this.onGpu && f.precision) options.precision = f.precision;
            if (this.isRecognition && !this.hasBaseModel && f.architecture) {
                options.architecture = f.architecture;
            }
            const extra = this.parseExtra(f.extra);
            if (options.architecture === "ppocrv6" && f.variant) extra.variant = f.variant;
            if (Object.keys(extra).length) options.extra = extra;
            return options;
        },
        /**
         * In words, what the chosen settings do
         */
        summary() {
            const d = this.defaults;
            if (!d.epochs) {
                return this.baseFailed
                    ? "The base model could not be read: its default settings are unknown."
                    : "Reading the base model's default settings…";
            }
            const o = { ...d, ...this.options, ...(this.options.extra || {}) };
            const names = (this.hasBaseModel ? this.base.architectures : [])
                .map((name) => ARCHITECTURE_LABELS[name] || name).join(" and ");
            const parts = [`${names ? `${names} model: up` : "Up"} to ${o.epochs} epochs`];
            if (o.quit === "early") {
                parts.push(`stops after ${o.lag} without improvement`);
            }
            if (this.isRecognition && o.batch_size) {
                parts.push(`in batches of ${o.batch_size} lines`);
            }
            let text = parts.join(", ") + ".";
            if (this.mode === "faster" && this.options.freeze_backbone) {
                text += " Starts by training only the base model's last layer.";
            }
            if (this.mode !== "faster" && this.info?.device === "cpu" && !this.onGpu) {
                text += " This server trains on its CPU: Faster finishes sooner.";
            }
            return text;
        },
        errorList() {
            const list = this.invalid.map((key) => `${key}: not a number (use 0.0005 or 5e-4).`);
            const walk = (errors, prefix) => {
                Object.entries(errors || {}).forEach(([key, value]) => {
                    if (Array.isArray(value)) {
                        const label = key === "non_field_errors" ? "" : `${key}: `;
                        list.push(`${prefix}${label}${value.join(" ")}`);
                    } else if (value && typeof value === "object") {
                        walk(value, `${prefix}${key}.`);
                    } else {
                        list.push(`${prefix}${key}: ${value}`);
                    }
                });
            };
            walk(this.errors, "");
            return list;
        },
    },
    watch: {
        options: {
            deep: true,
            immediate: true,
            handler(options) {
                this.$emit("input", options);
            },
        },
        baseModel: {
            immediate: true,
            handler: "readBaseModel",
        },
        schedules(schedules) {
            if (!schedules.includes(this.fields.schedule)) this.fields.schedule = "";
        },
        onGpu(onGpu) {
            // the shorter run was only picked for the CPU
            if (this.autoFaster) this.mode = onGpu ? "default" : "faster";
        },
    },
    async mounted() {
        try {
            const { data } = await retrieveTrainingInfo();
            this.info = data;
            // without a GPU, the shorter run is the better start
            if (data.available && data.device === "cpu" && !this.onGpu) {
                this.mode = "faster";
                this.autoFaster = true;
            }
        } catch (error) {
            // our endpoints missing: train the upstream way, without settings
            this.info = null;
        }
    },
    methods: {
        pickMode(mode) {
            this.mode = mode;
            this.autoFaster = false;
        },
        /**
         * The base model's architecture and defaults, for the one picked last
         */
        async readBaseModel(pk) {
            this.base = null;
            this.baseFailed = false;
            if (!pk) return;
            try {
                const { data } = await retrieveBaseModelTraining(pk);
                if (this.baseModel === pk) this.base = data;
            } catch (error) {
                if (this.baseModel === pk) this.baseFailed = true;
            }
        },
        /**
         * The default an empty field keeps: "Varies" when the parts of a
         * segmentation model have their own
         */
        placeholder(key) {
            const value = this.defaults[key];
            if (value === null) return "Varies";
            return value === undefined ? "" : String(value);
        },
        defaultLabel(label) {
            return label ? `Default (${label})` : "Default";
        },
        /**
         * 0.0005 as 5e-4, the way learning rates are usually written
         */
        formatRate(rate) {
            if (rate === undefined || rate === null) return "";
            return rate < 0.01 ? Number(rate).toExponential() : String(rate);
        },
        /**
         * 5e-4 as "5e-4 (0.0005) · medium", for people who don't read 5e-4
         */
        rateLabel(rate) {
            if (rate === undefined || rate === null || rate === "") return "";
            const value = Number(rate);
            const pace = RATE_PACES.find(([floor]) => value >= floor)[1];
            const short = this.formatRate(value);
            const decimal = value.toFixed(10).replace(/0+$/, "");
            return short === decimal ? `${short} · ${pace}` : `${short} (${decimal}) · ${pace}`;
        },
        precisionLabel(precision) {
            return PRECISION_LABELS[precision] || precision;
        },
        scheduleLabel(schedule) {
            return SCHEDULE_LABELS[schedule] || schedule || "";
        },
        /**
         * "name = value" lines, or ketos options ("--sched-patience 10
         * --augment"), to an object; the server maps ketos's names
         */
        parseExtra(text) {
            const extra = {};
            (text || "").split(/\n|,/).forEach((line) => {
                const trimmed = line.trim();
                if (trimmed.startsWith("-")) {
                    const tokens = trimmed.split(/\s+/);
                    tokens.forEach((token, i) => {
                        if (!token.startsWith("-")) return;
                        const next = tokens[i + 1];
                        const [key, inline] = token.replace(/^-+/, "").split("=");
                        extra[key] = inline !== undefined
                            ? inline
                            : next && !next.startsWith("-") ? next : "";
                    });
                    return;
                }
                const match = trimmed.match(/^([A-Za-z_][\w-]*)\s*[=:]\s*(.*)$/);
                if (match) extra[match[1]] = match[2].trim();
            });
            return extra;
        },
    },
};
</script>

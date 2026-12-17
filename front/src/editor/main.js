// the virtual keyboard (window.enableVirtualKeyboard), used only by the
// editor's panels: 7.7 MiB, so not in the vendor bundle every page loads
import "@escriptorium/virtual-keyboard/dist-lib/content.js";
import store from "./index.js";
import Editor from "../../vue/components/Editor.vue";

export var partVM = new Vue({
    el: "#editor",
    store,
    components: {
        editor: Editor,
    },
});

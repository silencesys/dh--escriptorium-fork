import store from "./index.js";
import Editor from "../../vue/components/Editor.vue";
import { loadVirtualKeyboard } from "../../vue/components/VirtualKeyboard/loadKeyboard";

export var partVM = new Vue({
    el: "#editor",
    store,
    components: {
        editor: Editor,
    },
});

// the panels' virtual keyboard (window.enableVirtualKeyboard), once the
// editor shows: its own chunk, too big to hold the page back
loadVirtualKeyboard();

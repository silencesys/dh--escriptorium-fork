import store from "./index.js";
import mountPage from "../../vue/exports/mountPage";
import Editor from "../../vue/components/Editor.vue";
import { loadVirtualKeyboard } from "../../vue/components/VirtualKeyboard/loadKeyboard";

mountPage({
    el: "#editor",
    store,
    components: {
        editor: Editor,
    },
}).then(() => {
    // the panels' virtual keyboard (window.enableVirtualKeyboard), once the
    // editor shows: its own chunk, too big to hold the page back
    loadVirtualKeyboard();
});

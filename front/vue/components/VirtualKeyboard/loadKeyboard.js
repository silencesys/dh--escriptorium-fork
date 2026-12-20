/**
 * The virtual keyboard (@escriptorium/virtual-keyboard, 7.7 MiB) is a chunk of
 * its own: the editor shows without waiting for it, and loads it right after.
 */
let loading = null;

export function loadVirtualKeyboard() {
    if (!loading) {
        loading = import(
            /* webpackChunkName: "virtualKeyboard" */
            "@escriptorium/virtual-keyboard/dist-lib/content.js"
        );
    }
    return loading;
}

/**
 * Run `enable` (which calls window.enableVirtualKeyboard on `field`) at once
 * when the keyboard is loaded, else once it is; a field focused meanwhile is
 * focused again, so the keyboard opens on it.
 */
export function withVirtualKeyboard(field, enable) {
    if (window.enableVirtualKeyboard) {
        enable();
        return;
    }
    loadVirtualKeyboard().then(() => {
        if (!enable()) return;
        if (document.activeElement === field) {
            field.blur();
            field.focus();
        }
    });
}

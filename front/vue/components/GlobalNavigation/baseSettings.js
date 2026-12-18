/*
 * Instance and user settings the base template writes on the standalone
 * navigation's mount point (#vue-global-nav) on every page. Read once when the
 * bundle loads (the standalone app replaces that element later), so Vue pages
 * get them without their Django templates having to pass them in.
 */
const mountPoint = document.querySelector("#vue-global-nav > global-navigation");

const flag = (name) => mountPoint?.getAttribute(`:${name}`) === "true";

// the logout form's token: the base template's, else Django's CSRF cookie
const cookie = (name) => document.cookie.split("; ")
    .find((part) => part.startsWith(`${name}=`))?.slice(name.length + 1) || "";

// the languages one may switch to: [{ code, name }]
const languages = () => {
    try {
        return JSON.parse(mountPoint?.getAttribute(":languages") || "[]");
    } catch {
        return [];
    }
};

export default {
    isAuthenticated: flag("is-authenticated"),
    // said by the base template: not merely the absence of the flag
    signedOut: mountPoint?.getAttribute(":is-authenticated") === "false",
    searchDisabled: flag("search-disabled"),
    csrfToken: mountPoint?.getAttribute("csrf-token") || cookie("csrftoken"),
    setLanguageUrl: mountPoint?.getAttribute("set-language-url") || "",
    languages: languages(),
    currentLanguage: mountPoint?.getAttribute("current-language") || "en",
    languageLabel: mountPoint?.getAttribute("language-label") || "Switch language",
};

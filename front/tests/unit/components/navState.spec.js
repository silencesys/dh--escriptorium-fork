const loadNavState = () => {
    let module;
    jest.isolateModules(() => {
        module = require("../../../vue/components/GlobalNavigation/navState");
    });
    return module;
};

describe("navState", () => {
    afterEach(() => {
        document.body.innerHTML = "";
        document.documentElement.className = "";
        localStorage.clear();
    });

    it("follows the user's choice", () => {
        const { navState, setNavCollapsed } = loadNavState();
        expect(navState.collapsed).toBe(false);
        setNavCollapsed(true);
        expect(navState.collapsed).toBe(true);
        expect(localStorage.getItem("escr-nav-collapsed")).toBe("true");
    });

    it("stays collapsed signed out, without changing the user's choice", () => {
        document.body.innerHTML = "<div id=\"vue-global-nav\">"
            + "<global-navigation :is-authenticated=\"false\"></global-navigation></div>";
        const { navState, setNavCollapsed } = loadNavState();
        expect(navState.collapsed).toBe(true);
        expect(document.documentElement.classList.contains("escr-nav-collapsed")).toBe(true);
        setNavCollapsed(false);
        expect(navState.collapsed).toBe(true);
        expect(localStorage.getItem("escr-nav-collapsed")).toBe(null);
    });
});

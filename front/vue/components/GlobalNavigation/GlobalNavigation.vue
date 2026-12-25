<template>
    <nav class="escr-global-nav">
        <a
            href="/"
            class="escr-nav-logo"
            aria-label="eScriptorium"
        >
            <EscrLogo />
        </a>
        <div class="escr-upper-navgroup">
            <VMenu
                v-if="isAuthenticated && !searchDisabled"
                placement="right-start"
                theme="vertical-menu"
                :triggers="['click']"
            >
                <button
                    v-if="isAuthenticated && !searchDisabled"
                    v-tooltip="navTip($gettext('Search'))"
                    href="/search/"
                    :aria-label="$gettext('global search')"
                    class="escr-global-search"
                    :class="{
                        'escr-globalnav-icon': true,
                        'escr-globalnav-icon-active': ['/search/', '/find-replace/'].some(
                            (page) => location.href.endsWith(page)
                        ),
                    }"
                >
                    <SearchIcon />
                    <span v-translate>Search</span>
                </button>

                <template #popper>
                    <ul class="escr-vertical-menu escr-tasks-menu">
                        <li>
                            <a href="/search/">
                                <span v-translate>Search</span>
                            </a>
                        </li>
                        <li>
                            <a href="/find-replace/">
                                <span v-translate>Find and Replace</span>
                            </a>
                        </li>
                    </ul>
                </template>
            </VMenu>
            <a
                v-if="isAuthenticated"
                v-tooltip="navTip($gettext('Projects'))"
                href="/projects/"
                :aria-label="$gettext('projects list')"
                :class="{
                    'escr-globalnav-icon': true,
                    'escr-globalnav-icon-active': location.href.endsWith('/projects/'),
                }"
            >
                <ProjectsIcon />
                <span v-translate>Projects</span>
            </a>
            <a
                v-if="isAuthenticated"
                v-tooltip="navTip($gettext('Models'))"
                href="/models/"
                :aria-label="$gettext('models list')"
                :class="{
                    'escr-globalnav-icon': true,
                    'escr-globalnav-icon-active': location.href.endsWith('/models/'),
                }"
            >
                <ModelsIcon />
                <span v-translate>Models</span>
            </a>
            <!-- groups (Training, Tasks); collapsed, each opens as a menu beside the rail -->
            <div
                v-for="group in visibleGroups"
                :key="group.key"
                class="escr-nav-group"
            >
                <VMenu
                    placement="right-start"
                    theme="vertical-menu"
                    :distance="12"
                    :triggers="['click']"
                    :disabled="!collapsed"
                >
                    <button
                        v-tooltip="navTip(group.label)"
                        type="button"
                        :aria-controls="`escr-nav-${group.key}`"
                        :aria-expanded="isExpanded(group) ? 'true' : 'false'"
                        :class="{
                            'escr-globalnav-icon': true,
                            'escr-nav-group-toggle': true,
                            'escr-globalnav-icon-active':
                                !isExpanded(group) && group.pages.some(isCurrent),
                        }"
                        @click="toggleGroup(group)"
                    >
                        <component :is="group.icon" />
                        <span>{{ group.label }}</span>
                        <ChevronDownIcon
                            :class="{
                                'escr-nav-chevron': true,
                                'escr-nav-chevron--open': openGroups[group.key],
                            }"
                        />
                    </button>
                    <template #popper>
                        <p class="escr-nav-flyout-title">
                            {{ group.label }}
                        </p>
                        <ul class="escr-vertical-menu escr-tasks-menu">
                            <li
                                v-for="item in group.pages"
                                :key="item.href"
                            >
                                <a
                                    :href="item.href"
                                    :aria-current="isCurrent(item) ? 'page' : null"
                                    :class="{ preselected: isCurrent(item) }"
                                >
                                    <span>{{ item.label }}</span>
                                </a>
                            </li>
                        </ul>
                    </template>
                </VMenu>
                <ul
                    v-show="isExpanded(group)"
                    :id="`escr-nav-${group.key}`"
                    class="escr-nav-submenu"
                >
                    <li
                        v-for="item in group.pages"
                        :key="item.href"
                    >
                        <a
                            :href="item.href"
                            :aria-current="isCurrent(item) ? 'page' : null"
                            :class="{
                                'escr-globalnav-icon': true,
                                'escr-globalnav-icon-active': isCurrent(item),
                            }"
                        >
                            <span>{{ item.label }}</span>
                        </a>
                    </li>
                </ul>
            </div>
            <a
                v-if="isAuthenticated"
                v-tooltip="navTip($gettext('Teams'))"
                href="/profile/teams/"
                :aria-label="$gettext('teams page')"
                :class="{
                    'escr-globalnav-icon': true,
                    'escr-globalnav-icon-active': location.href.endsWith('/profile/teams/'),
                }"
            >
                <TeamsIcon />
                <span v-translate>Teams</span>
            </a>
            <!-- actions of the current page (EscrPage passes its EscrSidebar) -->
            <div
                v-if="$scopedSlots.contextual"
                class="escr-contextual-navgroup"
            >
                <slot name="contextual" />
            </div>
        </div>
        <button
            v-if="!collapseLocked"
            v-tooltip="navTip($gettext('Expand sidebar'))"
            type="button"
            class="escr-globalnav-icon escr-nav-collapse"
            :aria-label="collapsed ? $gettext('Expand sidebar') : $gettext('Collapse sidebar')"
            :aria-expanded="collapsed ? 'false' : 'true'"
            @click="toggleCollapsed"
        >
            <PanelLeftOpenIcon v-if="collapsed" />
            <PanelLeftCloseIcon v-else />
            <span v-translate>Collapse sidebar</span>
        </button>
        <!--
            Top bar, on one line with the logo: the page's breadcrumbs (passed
            by EscrPage, or by a Django page's {% breadcrumbs %}) or, when the
            page has none, its title; the profile menu on the right.
        -->
        <header class="escr-topbar">
            <slot name="crumbs">
                <EscrBreadcrumbs :items="crumbs" />
            </slot>
            <LanguageSwitcher
                v-if="setLanguageUrl && languages.length > 1"
                class="escr-language-switcher"
                placement="bottom-end"
                :set-language-url="setLanguageUrl"
                :languages="languages"
                :current-language="currentLanguage"
                :label="languageLabel"
                :csrf-token="csrfToken"
            />
            <EscrThemeSwitch />
            <VMenu
                v-if="isAuthenticated"
                placement="bottom-end"
                theme="vertical-menu"
                :triggers="['click']"
            >
                <button
                    :aria-label="$gettext('expand user profile menu')"
                    :class="{
                        'escr-profile-button': true,
                        'escr-profile-button--active': profilePages.some(
                            (page) => location.href.endsWith(page)
                        ),
                    }"
                    type="button"
                >
                    <span
                        class="escr-avatar"
                        aria-hidden="true"
                    >{{ initials }}</span>
                </button>
                <template #popper>
                    <ul class="escr-vertical-menu">
                        <li>
                            <a href="/profile/">
                                <span v-translate>Profile Settings</span>
                            </a>
                        </li>
                        <li>
                            <a href="/password_change/">
                                <span v-translate>Change Password</span>
                            </a>
                        </li>
                        <li v-if="canInvite">
                            <a href="/invite/">
                                <span v-translate>Invite Users</span>
                            </a>
                        </li>
                        <li
                            v-if="isStaff"
                            class="new-section"
                        >
                            <a href="/quotas/instance/">
                                <span v-translate>Leaderboard</span>
                            </a>
                        </li>
                        <li v-if="isSuperuser">
                            <a href="/instance/status/">
                                <span v-translate>Instance Status</span>
                            </a>
                        </li>
                        <li v-if="isStaff">
                            <a href="/admin/">
                                <span v-translate>Site Administration</span>
                            </a>
                        </li>
                        <li class="new-section">
                            <!-- logging out changes state: a POST, not a link -->
                            <form
                                method="post"
                                action="/logout/"
                            >
                                <input
                                    type="hidden"
                                    name="csrfmiddlewaretoken"
                                    :value="csrfToken"
                                >
                                <button type="submit">
                                    <span v-translate>Logout</span>
                                </button>
                            </form>
                        </li>
                    </ul>
                </template>
            </VMenu>
            <a
                v-else
                href="/login"
                :aria-label="$gettext('sign in')"
                class="escr-profile-signin"
            >
                <SignInIcon />
                <span v-translate>Sign in</span>
            </a>
        </header>
    </nav>
</template>
<script>
import { Menu as VMenu, VTooltip } from "floating-vue";
import { ChevronDown, PanelLeftClose, PanelLeftOpen } from "lucide";
import EscrBreadcrumbs from "../Breadcrumbs/Breadcrumbs.vue";
import EscrLogo from "../Icons/EscrLogo/EscrLogo.vue";
import {
    ModelsIcon,
    PeopleIcon as TeamsIcon,
    ProjectsIcon,
    SearchIcon,
    SignInIcon,
    TasksIcon,
    TrainingIcon,
} from "../Icons/Lucide/icons";
import lucideIcon from "../Icons/Lucide/lucideIcon";
import LanguageSwitcher from "../LanguageSwitcher/LanguageSwitcher.vue";
import EscrThemeSwitch from "../ThemeSwitch/ThemeSwitch.vue";
import "../Breadcrumbs/Breadcrumbs.css";
import "../VerticalMenu/VerticalMenu.css";
import "./GlobalNavigation.css";
import { mapActions, mapState } from "vuex";
import baseSettings from "./baseSettings";
import { navState, setNavCollapsed } from "./navState";

// the main menu's icons: all Lucide (Icons/Lucide/icons.js), one stroke and size
const ChevronDownIcon = lucideIcon(ChevronDown);
const PanelLeftCloseIcon = lucideIcon(PanelLeftClose);
const PanelLeftOpenIcon = lucideIcon(PanelLeftOpen);

// an open group stays open across pages (localStorage)
const groupOpenKey = (key) => `escr-nav-${key}-open`;

export default {
    name: "EscrGlobalNavigation",
    components: {
        ChevronDownIcon,
        EscrBreadcrumbs,
        EscrLogo,
        EscrThemeSwitch,
        LanguageSwitcher,
        ModelsIcon,
        PanelLeftCloseIcon,
        PanelLeftOpenIcon,
        ProjectsIcon,
        SearchIcon,
        SignInIcon,
        TeamsIcon,
        VMenu,
    },
    directives: {
        tooltip: VTooltip,
    },
    props: {
        // all default to what the base template says (see baseSettings.js)
        isAuthenticated: {
            type: Boolean,
            default: () => baseSettings.isAuthenticated,
        },
        searchDisabled: {
            type: Boolean,
            default: () => baseSettings.searchDisabled,
        },
        /**
         * For the logout and language forms. Vue pages that draw the
         * navigation themselves (EscrPage, the editor) don't pass it: the base
         * template's then.
         */
        csrfToken: {
            type: String,
            default: () => baseSettings.csrfToken,
        },
        setLanguageUrl: {
            type: String,
            default: () => baseSettings.setLanguageUrl,
        },
        /** Objects with the `code` and the local `name` of a language. */
        languages: {
            type: Array,
            default: () => baseSettings.languages,
        },
        currentLanguage: {
            type: String,
            default: () => baseSettings.currentLanguage,
        },
        languageLabel: {
            type: String,
            default: () => baseSettings.languageLabel,
        },
    },
    data() {
        return {
            crumbs: [],
            openGroups: { training: false, tasks: false },
        };
    },
    computed: {
        ...mapState({
            canInvite: (state) => state.user.canInvite,
            canTrain: (state) => state.user.canTrain,
            isStaff: (state) => state.user.isStaff,
            firstName: (state) => state.user.firstName,
            isSuperuser: (state) => state.user.isSuperuser,
            username: (state) => state.user.username,
        }),
        /** True when the navigation is narrowed to its icons. */
        collapsed() {
            return navState.collapsed;
        },
        /** Signed out, the navigation stays narrowed: there is nothing in it. */
        collapseLocked() {
            return navState.locked;
        },
        /** The menu's groups of pages; Training only for those who may train. */
        visibleGroups() {
            const groups = [
                {
                    key: "training",
                    label: this.$gettext("Training"),
                    icon: TrainingIcon,
                    visible: this.canTrain,
                    pages: [
                        { href: "/training/", label: this.$gettext("Train a Model") },
                        // a run's page belongs to it too
                        {
                            href: "/training/runs/",
                            label: this.$gettext("Training Runs"),
                            prefix: true,
                        },
                    ],
                },
                {
                    key: "tasks",
                    label: this.$gettext("Tasks"),
                    icon: TasksIcon,
                    visible: true,
                    pages: [
                        { href: "/quotas/", label: this.$gettext("My Tasks") },
                        { href: "/downloads/", label: this.$gettext("My Exports") },
                        { href: "/documents/tasks/", label: this.$gettext("Task Monitoring") },
                    ],
                },
            ];
            return this.isAuthenticated ? groups.filter((group) => group.visible) : [];
        },
        /** First letter of the name, for the profile avatar. */
        initials() {
            const name = (this.firstName || this.username || "").trim();
            return name ? name.slice(0, 1).toUpperCase() : "·";
        },
        location() {
            // helper to access window object from within template
            return window.location;
        },
        profilePages() {
            // pages that will trigger the "profile" button to be in the active state
            return [
                "/profile/",
                "/password_change/",
                "/invite/",
                "/quotas/instance/",
                "/instance/status/",
            ];
        },
    },
    watch: {
        // Training shows once we know the user may train: open it on its pages
        canTrain() {
            this.openCurrentGroup();
        },
    },
    mounted() {
        this.crumbs = this.getCrumbs();
        // open a group on its own pages, otherwise as the user left it
        Object.keys(this.openGroups).forEach((key) => {
            this.openGroups[key] = localStorage.getItem(groupOpenKey(key)) === "true";
        });
        this.openCurrentGroup();
        if (this.isAuthenticated) {
            this.fetchCurrentUser();
        }
    },
    methods: {
        ...mapActions("user", [
            "fetchCurrentUser",
        ]),
        /**
         * Crumb for pages without breadcrumbs: the page's <title> ("eScriptorium - X"),
         * or its first heading when the template kept the default title.
         */
        isCurrent(item) {
            const path = window.location.pathname;
            return path === item.href || (item.prefix && path.startsWith(item.href));
        },
        /** A group's pages are listed inline only in the full-width navigation. */
        isExpanded(group) {
            return this.openGroups[group.key] && !this.collapsed;
        },
        openCurrentGroup() {
            this.visibleGroups.forEach((group) => {
                if (group.pages.some(this.isCurrent)) this.openGroups[group.key] = true;
            });
        },
        toggleGroup(group) {
            // collapsed, the click opens the group's menu instead
            if (this.collapsed) return;
            this.openGroups[group.key] = !this.openGroups[group.key];
            localStorage.setItem(groupOpenKey(group.key), String(this.openGroups[group.key]));
        },
        toggleCollapsed() {
            setNavCollapsed(!this.collapsed);
        },
        /** Label beside an icon-only row, shown while the navigation is collapsed. */
        navTip(content) {
            return {
                content,
                placement: "right",
                theme: "escr-tooltip-small",
                distance: 12,
                // hover only: after a click the focused row shouldn't keep its label up
                triggers: ["hover"],
                disabled: !this.collapsed,
            };
        },
        /**
         * A Django page's breadcrumbs ({% breadcrumbs %} in escr_ui.py), or
         * its title alone.
         */
        getCrumbs() {
            const data = document.getElementById("escr-breadcrumbs");
            if (data) {
                try {
                    const items = JSON.parse(data.textContent);
                    if (Array.isArray(items) && items.length) return items;
                } catch (error) {
                    // malformed: the title, as on any other page
                }
            }
            return [{ title: this.getPageTitle() }];
        },
        getPageTitle() {
            const title = document.title.replace(/^\s*eScriptorium\s*-\s*/, "").trim();
            if (title && title !== "Digital Library") return title;
            const heading = document.querySelector("#main h1, #main h2");
            return (heading && heading.textContent.trim()) || title || "eScriptorium";
        }
    }
}
</script>

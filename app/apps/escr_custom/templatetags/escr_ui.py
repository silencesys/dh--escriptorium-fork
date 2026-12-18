"""
Small helpers for our Django templates ({% load escr_ui %}):

- {% icon "cpu" %}: a Lucide icon (https://lucide.dev, ISC licence), drawn
  like the Vue UI's. The shapes are copied from the lucide package the front
  end uses; add one here when a template needs it.
- {% status_level "ok" %}: a level of the instance status, icon and label.
- {% breadcrumbs title url ... title %}: the page's breadcrumbs, for the top
  bar (GlobalNavigation.vue reads them, as the Vue pages pass theirs).
- {{ value|minutes }}: CPU/GPU minutes, as precise as their size needs.
"""
from django import template
from django.utils.html import format_html, format_html_join, json_script
from django.utils.translation import gettext_lazy as _

register = template.Library()

ICONS = {
    'cloud': [
        ('path', {'d': 'M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z'}),
    ],
    'activity': [
        ('path', {'d': 'M22 12h-2.48a2 2 0 0 0-1.93 1.46l-2.35 8.36a.25.25 0 0 1-.48 0L9.24 2.18a.25.25 0 0 0-.48 0l-2.35 8.36A2 2 0 0 1 4.49 12H2'}),
    ],
    'timer': [
        ('line', {'x1': '10', 'x2': '14', 'y1': '2', 'y2': '2'}),
        ('line', {'x1': '12', 'x2': '15', 'y1': '14', 'y2': '11'}),
        ('circle', {'cx': '12', 'cy': '14', 'r': '8'}),
    ],
    'database': [
        ('ellipse', {'cx': '12', 'cy': '5', 'rx': '9', 'ry': '3'}),
        ('path', {'d': 'M3 5V19A9 3 0 0 0 21 19V5'}),
        ('path', {'d': 'M3 12A9 3 0 0 0 21 12'}),
    ],
    'server': [
        ('rect', {'width': '20', 'height': '8', 'x': '2', 'y': '2', 'rx': '2', 'ry': '2'}),
        ('rect', {'width': '20', 'height': '8', 'x': '2', 'y': '14', 'rx': '2', 'ry': '2'}),
        ('line', {'x1': '6', 'x2': '6.01', 'y1': '6', 'y2': '6'}),
        ('line', {'x1': '6', 'x2': '6.01', 'y1': '18', 'y2': '18'}),
    ],
    'trophy': [
        ('path', {'d': 'M10 14.66V17a1 1 0 0 1-1 1 2 2 0 0 0-2 2v2'}),
        ('path', {'d': 'M14 14.66V17a1 1 0 0 0 1 1 2 2 0 0 1 2 2v2'}),
        ('path', {'d': 'M17.916 10H19.5A2.5 2.5 0 0 0 22 7.5V5a1 1 0 0 0-1-1h-3'}),
        ('path', {'d': 'M4 22h16'}),
        ('path', {'d': 'M6 9a6 6 0 0 0 12 0V3a1 1 0 0 0-1-1H7a1 1 0 0 0-1 1z'}),
        ('path', {'d': 'M6.084 10H4.5A2.5 2.5 0 0 1 2 7.5V5a1 1 0 0 1 1-1h3'}),
    ],
    'trending-down': [
        ('path', {'d': 'M16 17h6v-6'}),
        ('path', {'d': 'm22 17-8.5-8.5-5 5L2 7'}),
    ],
    'trending-up': [
        ('path', {'d': 'M16 7h6v6'}),
        ('path', {'d': 'm22 7-8.5 8.5-5-5L2 17'}),
    ],
    'minus': [
        ('path', {'d': 'M5 12h14'}),
    ],
    'triangle-exclamation-point': [
        ('path', {'d': 'm21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3'}),
        ('path', {'d': 'M12 9v4'}),
        ('path', {'d': 'M12 17h.01'}),
    ],
    'layers': [
        ('path', {'d': 'M12.83 2.18a2 2 0 0 0-1.66 0L2.6 6.08a1 1 0 0 0 0 1.83l8.58 3.91a2 2 0 0 0 1.66 0l8.58-3.9a1 1 0 0 0 0-1.83z'}),
        ('path', {'d': 'M2 12a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 12'}),
        ('path', {'d': 'M2 17a1 1 0 0 0 .58.91l8.6 3.91a2 2 0 0 0 1.65 0l8.58-3.9A1 1 0 0 0 22 17'}),
    ],
    'sliders-horizontal': [
        ('path', {'d': 'M10 5H3'}),
        ('path', {'d': 'M12 19H3'}),
        ('path', {'d': 'M14 3v4'}),
        ('path', {'d': 'M16 17v4'}),
        ('path', {'d': 'M21 12h-9'}),
        ('path', {'d': 'M21 19h-5'}),
        ('path', {'d': 'M21 5h-7'}),
        ('path', {'d': 'M8 10v4'}),
        ('path', {'d': 'M8 12H3'}),
    ],
    'chart-spline': [
        ('path', {'d': 'M3 3v16a2 2 0 0 0 2 2h16'}),
        ('path', {'d': 'M7 16c.5-2 1.5-7 4-7 2 0 2 3 4 3 2.5 0 4.5-5 5-7'}),
    ],
    'hard-drive': [
        ('path', {'d': 'M10 16h.01'}),
        ('path', {'d': 'M2.212 11.577a2 2 0 0 0-.212.896V18a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-5.527a2 2 0 0 0-.212-.896L18.55 5.11A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z'}),
        ('path', {'d': 'M21.946 12.013H2.054'}),
        ('path', {'d': 'M6 16h.01'}),
    ],
    'cpu': [
        ('path', {'d': 'M12 20v2'}), ('path', {'d': 'M12 2v2'}),
        ('path', {'d': 'M17 20v2'}), ('path', {'d': 'M17 2v2'}),
        ('path', {'d': 'M2 12h2'}), ('path', {'d': 'M2 17h2'}), ('path', {'d': 'M2 7h2'}),
        ('path', {'d': 'M20 12h2'}), ('path', {'d': 'M20 17h2'}), ('path', {'d': 'M20 7h2'}),
        ('path', {'d': 'M7 20v2'}), ('path', {'d': 'M7 2v2'}),
        ('rect', {'x': '4', 'y': '4', 'width': '16', 'height': '16', 'rx': '2'}),
        ('rect', {'x': '8', 'y': '8', 'width': '8', 'height': '8', 'rx': '1'}),
    ],
    'zap': [
        ('path', {'d': 'M15.914 4a1.5 1.5 0 00-2.474-1.561l-9 9A1.5 1.5 0 005.5 14h4.002a.5.5 0 01.471.666L8.086 20a1.5 1.5 0 002.475 1.56l9-9A1.5 1.5 0 0018.5 10h-3.997a.5.5 0 01-.472-.667z'}),
    ],
    'circle-check': [
        ('circle', {'cx': '12', 'cy': '12', 'r': '10'}),
        ('path', {'d': 'm16 9-5.5 5.5L8 12'}),
    ],
    'circle-x': [
        ('circle', {'cx': '12', 'cy': '12', 'r': '10'}),
        ('path', {'d': 'm15 9-6 6'}), ('path', {'d': 'm9 9 6 6'}),
    ],
    'loader-circle': [
        ('path', {'d': 'M21 12a9 9 0 1 1-6.219-8.56'}),
    ],
    'circle-dashed': [
        ('path', {'d': 'M10.1 2.182a10 10 0 0 1 3.8 0'}),
        ('path', {'d': 'M13.9 21.818a10 10 0 0 1-3.8 0'}),
        ('path', {'d': 'M17.609 3.721a10 10 0 0 1 2.69 2.7'}),
        ('path', {'d': 'M2.182 13.9a10 10 0 0 1 0-3.8'}),
        ('path', {'d': 'M20.279 17.609a10 10 0 0 1-2.7 2.69'}),
        ('path', {'d': 'M21.818 10.1a10 10 0 0 1 0 3.8'}),
        ('path', {'d': 'M3.721 6.391a10 10 0 0 1 2.7-2.69'}),
        ('path', {'d': 'M6.391 20.279a10 10 0 0 1-2.69-2.7'}),
    ],
    'ban': [
        ('circle', {'cx': '12', 'cy': '12', 'r': '10'}),
        ('path', {'d': 'M4.929 4.929 19.07 19.071'}),
    ],
    'circle-stop': [
        ('circle', {'cx': '12', 'cy': '12', 'r': '10'}),
        ('rect', {'x': '9', 'y': '9', 'width': '6', 'height': '6', 'rx': '1'}),
    ],
    'info': [
        ('circle', {'cx': '12', 'cy': '12', 'r': '10'}),
        ('path', {'d': 'M12 16v-4'}), ('path', {'d': 'M12 8h.01'}),
    ],
    'clock': [
        ('circle', {'cx': '12', 'cy': '12', 'r': '10'}),
        ('path', {'d': 'M12 6v6l4 2'}),
    ],
    'arrow-left': [
        ('path', {'d': 'm12 19-7-7 7-7'}), ('path', {'d': 'M19 12H5'}),
    ],
    'file-text': [
        ('path', {'d': 'M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 0 0 1 20 8v12a2 2 0 0 1-2 2z'}),
        ('path', {'d': 'M14 2v5a1 1 0 0 0 1 1h5'}),
        ('path', {'d': 'M10 9H8'}), ('path', {'d': 'M16 13H8'}), ('path', {'d': 'M16 17H8'}),
    ],
    'search': [
        ('path', {'d': 'm21 21-4.34-4.34'}), ('circle', {'cx': '11', 'cy': '11', 'r': '8'}),
    ],
    'x': [
        ('path', {'d': 'M18 6 6 18'}), ('path', {'d': 'm6 6 12 12'}),
    ],
    'trash-2': [
        ('path', {'d': 'M10 11v6'}), ('path', {'d': 'M14 11v6'}),
        ('path', {'d': 'M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6'}), ('path', {'d': 'M3 6h18'}),
        ('path', {'d': 'M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2'}),
    ],
    'arrow-up': [
        ('path', {'d': 'm5 12 7-7 7 7'}), ('path', {'d': 'M12 19V5'}),
    ],
    'arrow-down': [
        ('path', {'d': 'M12 5v14'}), ('path', {'d': 'm19 12-7 7-7-7'}),
    ],
    'users': [
        ('path', {'d': 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2'}),
        ('path', {'d': 'M16 3.128a4 4 0 0 1 0 7.744'}),
        ('path', {'d': 'M22 21v-2a4 4 0 0 0-3-3.87'}),
        ('circle', {'cx': '9', 'cy': '7', 'r': '4'}),
    ],
    'list-checks': [
        ('path', {'d': 'M13 5h8'}), ('path', {'d': 'M13 12h8'}), ('path', {'d': 'M13 19h8'}),
        ('path', {'d': 'm3 17 2 2 4-4'}), ('path', {'d': 'm3 7 2 2 4-4'}),
    ],
    'user': [
        ('path', {'d': 'M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2'}),
        ('circle', {'cx': '12', 'cy': '7', 'r': '4'}),
    ],
    'user-plus': [
        ('path', {'d': 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2'}),
        ('circle', {'cx': '9', 'cy': '7', 'r': '4'}),
        ('line', {'x1': '19', 'x2': '19', 'y1': '8', 'y2': '14'}),
        ('line', {'x1': '22', 'x2': '16', 'y1': '11', 'y2': '11'}),
    ],
    'user-minus': [
        ('path', {'d': 'M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2'}),
        ('circle', {'cx': '9', 'cy': '7', 'r': '4'}),
        ('line', {'x1': '22', 'x2': '16', 'y1': '11', 'y2': '11'}),
    ],
    'key-round': [
        ('path', {'d': 'M2.586 17.414A2 2 0 0 0 2 18.828V21a1 1 0 0 0 1 1h3a1 1 0 0 0 1-1v-1a1 1 0 0 1 '
                       '1-1h1a1 1 0 0 0 1-1v-1a1 1 0 0 1 1-1h.172a2 2 0 0 0 1.414-.586l.814-.814a6.5 6.5 '
                       '0 1 0-4-4z'}),
        ('circle', {'cx': '16.5', 'cy': '7.5', 'r': '.5', 'fill': 'currentColor'}),
    ],
    'copy': [
        ('rect', {'width': '14', 'height': '14', 'x': '8', 'y': '8', 'rx': '2', 'ry': '2'}),
        ('path', {'d': 'M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2'}),
    ],
    'check': [
        ('path', {'d': 'M20 6 9 17l-5-5'}),
    ],
    'refresh-cw': [
        ('path', {'d': 'M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8'}), ('path', {'d': 'M21 3v5h-5'}),
        ('path', {'d': 'M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16'}), ('path', {'d': 'M8 16H3v5'}),
    ],
    'download': [
        ('path', {'d': 'M12 15V3'}), ('path', {'d': 'M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4'}),
        ('path', {'d': 'm7 10 5 5 5-5'}),
    ],
    'file': [
        ('path', {'d': 'M6 22a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h8a2.4 2.4 0 0 1 1.704.706l3.588 3.588A2.4 2.4 '
                       '0 0 1 20 8v12a2 2 0 0 1-2 2z'}),
        ('path', {'d': 'M14 2v5a1 1 0 0 0 1 1h5'}),
    ],
    'mail': [
        ('path', {'d': 'm22 7-8.991 5.727a2 2 0 0 1-2.009 0L2 7'}),
        ('rect', {'x': '2', 'y': '4', 'width': '20', 'height': '16', 'rx': '2'}),
    ],
    'log-out': [
        ('path', {'d': 'm16 17 5-5-5-5'}), ('path', {'d': 'M21 12H9'}),
        ('path', {'d': 'M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4'}),
    ],
    'send': [
        ('path', {'d': 'M14.536 21.686a.5.5 0 0 0 .937-.024l6.5-19a.496.496 0 0 0-.635-.635l-19 6.5a.5.5 0 0 0-.024.937l7.93 '
                       '3.18a2 2 0 0 1 1.112 1.11z'}),
        ('path', {'d': 'm21.854 2.147-10.94 10.939'}),
    ],
    'arrow-right-left': [
        ('path', {'d': 'm16 3 4 4-4 4'}), ('path', {'d': 'M20 7H4'}), ('path', {'d': 'm8 21-4-4 4-4'}),
        ('path', {'d': 'M4 17h16'}),
    ],
    'scan-text': [
        ('path', {'d': 'M3 7V5a2 2 0 0 1 2-2h2'}), ('path', {'d': 'M17 3h2a2 2 0 0 1 2 2v2'}),
        ('path', {'d': 'M21 17v2a2 2 0 0 1-2 2h-2'}), ('path', {'d': 'M7 21H5a2 2 0 0 1-2-2v-2'}),
        ('path', {'d': 'M7 8h8'}), ('path', {'d': 'M7 12h10'}), ('path', {'d': 'M7 16h6'}),
    ],
    'pen-line': [
        ('path', {'d': 'M13 21h8'}),
        ('path', {'d': 'M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 '
                       '.623.622l4.353-1.32a2 2 0 0 0 .83-.497z'}),
    ],
    'brain-circuit': [
        ('path', {'d': 'M12 13h4'}), ('path', {'d': 'M12 18h6a2 2 0 012 2v1'}), ('path', {'d': 'M12 8h8'}),
        ('path', {'d': 'M12 9a4.17 4.17 0 01-3 4'}), ('path', {'d': 'M16 8V5a2 2 0 012-2'}),
        ('path', {'d': 'M6 18a4 4 0 01-2-7.465'}), ('path', {'d': 'M6.004 5.125a4 4 0 00-2.526 5.77'}),
        ('path', {'d': 'M6.294 6.294A3 3 0 1112 5v13a4 4 0 11-7.967-.518'}),
        ('circle', {'cx': '16', 'cy': '13', 'r': '0.5', 'fill': 'currentColor'}),
        ('circle', {'cx': '18', 'cy': '3', 'r': '0.5', 'fill': 'currentColor'}),
        ('circle', {'cx': '20', 'cy': '21', 'r': '0.5', 'fill': 'currentColor'}),
        ('circle', {'cx': '20', 'cy': '8', 'r': '0.5', 'fill': 'currentColor'}),
    ],
    'log-in': [
        ('path', {'d': 'm10 17 5-5-5-5'}), ('path', {'d': 'M15 12H3'}),
        ('path', {'d': 'M15 3h4a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-4'}),
    ],
    'book-open': [
        ('path', {'d': 'M12 5v16'}),
        ('path', {'d': 'M20.001 19A2 2 0 0022 17V5a2 2 0 00-1.999-2L16 3.002A5 5 0 0012 5a5 5 0 00-4-2H4a2 2 0 '
                       '00-2 2v12a2 2 0 001.999 2H8a5 5 0 014 2 5 5 0 014-2z'}),
    ],
    'layout-grid': [
        ('rect', {'width': '7', 'height': '7', 'x': '3', 'y': '3', 'rx': '1'}),
        ('rect', {'width': '7', 'height': '7', 'x': '14', 'y': '3', 'rx': '1'}),
        ('rect', {'width': '7', 'height': '7', 'x': '14', 'y': '14', 'rx': '1'}),
        ('rect', {'width': '7', 'height': '7', 'x': '3', 'y': '14', 'rx': '1'}),
    ],
    'list': [
        ('path', {'d': 'M3 5h.01'}), ('path', {'d': 'M3 12h.01'}), ('path', {'d': 'M3 19h.01'}),
        ('path', {'d': 'M8 5h13'}), ('path', {'d': 'M8 12h13'}), ('path', {'d': 'M8 19h13'}),
    ],
    'globe': [
        ('circle', {'cx': '12', 'cy': '12', 'r': '10'}),
        ('path', {'d': 'M12 2a14.5 14.5 0 0 0 0 20 14.5 14.5 0 0 0 0-20'}),
        ('path', {'d': 'M2 12h20'}),
    ],
    'lock': [
        ('rect', {'width': '18', 'height': '11', 'x': '3', 'y': '11', 'rx': '2', 'ry': '2'}),
        ('path', {'d': 'M7 11V7a5 5 0 0 1 10 0v4'}),
    ],
    'share-2': [
        ('circle', {'cx': '18', 'cy': '5', 'r': '3'}),
        ('circle', {'cx': '6', 'cy': '12', 'r': '3'}),
        ('circle', {'cx': '18', 'cy': '19', 'r': '3'}),
        ('line', {'x1': '8.59', 'x2': '15.42', 'y1': '13.51', 'y2': '17.49'}),
        ('line', {'x1': '15.41', 'x2': '8.59', 'y1': '6.51', 'y2': '10.49'}),
    ],
}

# a level of the instance status (escriptorium/status.py): icon and words,
# never the colour alone
LEVELS = {
    'ok': ('circle-check', _('OK')),
    'info': ('info', _('Idle')),
    'warning': ('triangle-exclamation-point', _('Warning')),
    'error': ('circle-x', _('Error')),
}


@register.simple_tag
def icon(name, size=16, css_class=''):
    """An inline, decorative (aria-hidden) Lucide icon."""
    nodes = format_html_join(
        '', '<{} {}/>',
        ((tag, format_html_join(' ', '{}="{}"', attrs.items())) for tag, attrs in ICONS[name]),
    )
    return format_html(
        '<svg class="escr-icon {}" xmlns="http://www.w3.org/2000/svg" width="{}" height="{}" '
        'viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{}</svg>',
        css_class, size, size, nodes,
    )


@register.simple_tag
def status_level(status):
    """An instance status level ('ok', 'warning'...) as icon and label."""
    name, label = LEVELS.get(status, ('info', status))
    return format_html('<span class="escr-level escr-level--{}">{}{}</span>', status, icon(name, 14), label)


@register.simple_tag
def breadcrumbs(*parts):
    """Titles and links in turn, ending with the page's own title."""
    items = [{'title': str(title), 'href': href} for title, href in zip(parts[0::2], parts[1::2])]
    if len(parts) % 2:
        items.append({'title': str(parts[-1])})
    return json_script(items, 'escr-breadcrumbs')


@register.filter
def minutes(value):
    """1234.5 -> "1,235", 12.34 -> "12.3", 0.0123 -> "0.01", tiny -> "<0.01"."""
    value = float(value or 0)
    if value == 0:
        return '0'
    if value < 0.01:
        return '<0.01'
    if value < 10:
        return f'{value:.2f}'
    if value < 100:
        return f'{value:.1f}'
    return f'{value:,.0f}'

(() => {
    'use strict';
    const tabs = Array.from(document.querySelectorAll('[data-venue-tab]'));
    const panels = Array.from(document.querySelectorAll('[data-venue-panel]'));
    const selectTab = (id, updateUrl) => {
        const tab = tabs.find((x) => x.dataset.tabId === id);
        const panel = panels.find((x) => x.dataset.venuePanel === id);
        if (!tab || !panel) return;
        tabs.forEach((x) => {
            const selected = x === tab;
            x.classList.toggle('is-current', selected);
            if (selected) x.setAttribute('aria-current', 'page');
            else x.removeAttribute('aria-current');
        });
        panels.forEach((x) => {
            x.hidden = x !== panel;
            x.classList.toggle('is-current', x === panel);
        });
        if (updateUrl) window.history.replaceState({}, '', new URL(tab.href, window.location.href));
    };
    tabs.forEach((tab) => tab.addEventListener('click', (event) => {
        event.preventDefault();
        selectTab(tab.dataset.tabId, true);
    }));
    const percent = (n) => typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 1 ? (n * 100).toFixed(2) + '%' : '—';
    const ciText = (metric) => metric && metric.ci95 ?
        '95%信頼区間 ' + percent(metric.ci95.lower) + '〜' + percent(metric.ci95.upper) : '95%信頼区間 —';
    const metrics = {first: '1着率', top2: '2連対率', top3: '3連対率'};
    document.querySelectorAll('[data-basic-metric]').forEach((button) => {
        button.addEventListener('click', () => {
            const key = button.dataset.basicMetric;
            if (!Object.hasOwn(metrics, key)) return;
            document.querySelectorAll('[data-basic-metric]').forEach((x) => x.setAttribute('aria-pressed', String(x === button)));
            document.querySelectorAll('[data-basic-bar]').forEach((bar) => {
                const raw = bar.dataset[key];
                const n = raw === '' || raw === undefined ? null : Number(raw);
                const valid = typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 1;
                bar.querySelector('i')?.style.setProperty('--bar-value', (valid ? n * 100 : 0) + '%');
                const label = bar.querySelector('[data-bar-value]');
                if (label) label.textContent = percent(n);
            });
            const caption = document.querySelector('[data-basic-chart-caption]');
            if (caption) caption.textContent = '実進入コース別の' + metrics[key] + '（確定結果の有効レースのみ）';
        });
    });
    const element = document.getElementById('venue-stats-data');
    let venue;
    try { venue = element ? JSON.parse(element.textContent) : null; } catch { venue = null; }
    if (!venue || !Array.isArray(venue.courses)) return;
    document.querySelectorAll('[data-course-select]').forEach((button) => {
        button.addEventListener('click', () => {
            const number = Number(button.dataset.courseSelect);
            const course = venue.courses.find((x) => x.course === number);
            if (!course || !Number.isInteger(number) || number < 1 || number > 6) return;
            document.querySelectorAll('[data-course-select]').forEach((x) => {
                const selected = x === button;
                x.setAttribute('aria-pressed', String(selected));
                x.classList.toggle('is-selected', selected);
            });
            const cards = document.querySelectorAll('[data-course-metrics] .metric-card');
            Object.entries(metrics).forEach(([key, name], index) => {
                const card = cards[index];
                if (!card || !course[key]) return;
                card.querySelector('p').textContent = number + 'コース ' + name;
                card.querySelector('strong').textContent = percent(course[key].rate);
                card.querySelector('small').textContent = ciText(course[key]);
            });
            if (cards[3]) {
                cards[3].querySelector('strong').textContent = course.races.toLocaleString('ja-JP') + 'R';
                cards[3].querySelector('small').textContent = course.reference_value ? '参考値（100R未満）' : '品質条件を満たす';
            }
        });
    });
})();

'use strict';
// Opt-in artificial PostgreSQL output -> product JavaScript, with an offline DOM.
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const dataset = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const venue = dataset.venues.find(x => x.venue_code === 'KRY');
class Element {
    constructor(dataset = {}) {
        this.dataset = dataset; this.attrs = {}; this.children = {}; this.handlers = {};
        this.hidden = false; this.textContent = '';
        this.classList = {toggle: (key, value) => {this.attrs[key] = value;}};
        this.style = {setProperty() {}};
    }
    set innerHTML(value) {throw new Error('Unsafe DOM mutation');}
    setAttribute(key, value) {this.attrs[key] = value;}
    removeAttribute(key) {delete this.attrs[key];}
    addEventListener(key, handler) {this.handlers[key] = handler;}
    querySelector(key) {return this.children[key];}
    click() {this.handlers.click({preventDefault() {}});}
}
const tabs = ['basic','course','wind','race','popularity','payout'].map(tabId => {
    const x = new Element({tabId}); x.href = 'http://fixture.invalid/?tab=' + tabId; return x;
});
const panels = tabs.map(x => new Element({venuePanel:x.dataset.tabId}));
const buttons = venue.courses.map(x => new Element({courseSelect:String(x.course)}));
const cards = Array.from({length:4}, () => {
    const x = new Element(); for (const k of ['p','strong','small']) x.children[k] = new Element(); return x;
});
const data = new Element(); data.textContent = JSON.stringify(venue);
const selectors = {'[data-venue-tab]':tabs,'[data-venue-panel]':panels,'[data-course-select]':buttons,'[data-course-metrics] .metric-card':cards};
const document = {querySelectorAll:key=>selectors[key]||[],querySelector:()=>null,getElementById:()=>data};
const window = {location:{href:'http://fixture.invalid/'},history:{replaceState() {}}};
vm.runInNewContext(fs.readFileSync(path.resolve(__dirname,'../../../web/assets/js/venue_data.js'),'utf8'),{document,window,URL});
tabs.forEach((x, i) => {x.click(); panels.forEach((p,j) => assert.equal(p.hidden,i !== j));});
buttons.forEach((x, i) => {
    x.click(); const c = venue.courses[i];
    assert.equal(cards[0].children.strong.textContent, (c.first.rate*100).toFixed(2) + '%');
    assert.equal(cards[3].children.strong.textContent, c.races.toLocaleString('ja-JP') + 'R');
    assert.match(cards[0].children.small.textContent,/95%信頼区間/);
});
console.log('PASS: real PG generated JSON -> six tabs/six courses/rates/CI; offline DOM');

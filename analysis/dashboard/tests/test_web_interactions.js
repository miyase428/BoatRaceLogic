'use strict';
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const source = fs.readFileSync(path.resolve(__dirname, '../../../web/assets/js/venue_data.js'), 'utf8');
class Element {
    constructor(dataset = {}) { this.dataset = dataset; this.attrs = {}; this.listeners = {}; this.hidden = false; this.textContent = ''; this.children = {}; this.styles = {};
        this.classList = {toggle: (key, value) => {this.attrs[key] = value;}};
        this.style = {setProperty: (key, value) => {this.styles[key] = value;}};
    }
    set innerHTML(value) { throw new Error('unsafe HTML mutation'); }
    setAttribute(key, value) { this.attrs[key] = value; }
    removeAttribute(key) { delete this.attrs[key]; }
    addEventListener(key, handler) { this.listeners[key] = handler; }
    querySelector(key) { return this.children[key]; }
    click() { this.listeners.click({preventDefault() {}}); }
}
const tabs = ['basic', 'course'].map(tabId => {const e = new Element({tabId}); e.href = 'http://fixture.invalid/?tab=' + tabId; return e;});
const panels = ['basic', 'course'].map(venuePanel => new Element({venuePanel}));
const controls = ['first','top2','top3'].map(basicMetric => new Element({basicMetric}));
const bar = new Element({first:'.25',top2:'.5',top3:'.75'});
bar.children.i = new Element(); bar.children['[data-bar-value]'] = new Element();
const cards = Array.from({length:4},() => {const e=new Element();for(const key of ['p','strong','small'])e.children[key]=new Element();return e;});
const courseButtons = [1,2].map(n => new Element({courseSelect:String(n)}));
const metric = rate => ({rate,ci95:{lower:.1,upper:.5}});
const data = new Element();data.textContent=JSON.stringify({courses:[1,2].map(course => ({course,races:20,reference_value:true,first:metric(.25),top2:metric(.5),top3:metric(.75)}))});
const caption = new Element();let history=0;
const lists={'[data-venue-tab]':tabs,'[data-venue-panel]':panels,'[data-basic-metric]':controls,'[data-basic-bar]':[bar],'[data-course-select]':courseButtons,'[data-course-metrics] .metric-card':cards};
const document={querySelectorAll:key=>lists[key]||[],querySelector:()=>caption,getElementById:()=>data};
const window={location:{href:'http://fixture.invalid/'},history:{replaceState(){history++;}}};
vm.runInNewContext(source,{document,window,URL});
tabs[1].click();assert.equal(panels[0].hidden,true);assert.equal(panels[1].hidden,false);assert.equal(history,1);
controls[1].click();assert.equal(bar.children.i.styles['--bar-value'],'50%');assert.equal(bar.children['[data-bar-value]'].textContent,'50.00%');
courseButtons[1].click();assert.equal(cards[0].children.p.textContent,'2コース 1着率');assert.equal(cards[0].children.strong.textContent,'25.00%');assert.match(cards[0].children.small.textContent,/95%信頼区間/);assert.match(cards[3].children.small.textContent,/参考値/);
data.textContent='{';assert.doesNotThrow(()=>vm.runInNewContext(source,{document,window,URL}));
console.log('PASS: tabs, chart metric, course, CI, reference, malformed JSON, no innerHTML');

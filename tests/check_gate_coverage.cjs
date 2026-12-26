// Run with Node 18+ from the patched puriq-markets source root.
// This fixture exercises only the gate rendering function. No network or external DOM package.
'use strict';
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');

class Element {
  constructor(tag) {this.tag=tag; this.children=[]; this.attrs={};}
  setAttribute(k,v) {this.attrs[k]=v;}
  set textContent(v) {this.children=[String(v)];}
  get textContent() {return this.children.map(c=>typeof c==='string'?c:c.textContent).join('');}
  set innerHTML(v) {throw new Error('Unexpected HTML rendering');}
  append(...items) {this.children.push(...items);}
  replaceChildren(...items) {this.children=[];this.append(...items);}
}
const nodes = {gates:new Element('div'),doctrine:new Element('p')};
const document={
  getElementById: key=>nodes[key],
  createElement: tag=>new Element(tag),
  createDocumentFragment: ()=>new Element('fragment'),
};
const html=fs.readFileSync('static/index.html','utf8');
const source = html.match(/async function loadGates\(\)[\s\S]*?(?=\nload\(\); loadSparks\(\); loadGates\(\);)/);
assert(source);
let current;
const j = async url=>{assert.equal(url,'/api/puriq'); return current;};
const loadGates = vm.runInNewContext(source[0]+'\nloadGates', {document,j},{timeout:200});
const gate=(name,verdict)=>({gate:name,verdict,note:'Plain <b>text</b>',value:'<i>value</i>'});
async function verify() {
  const tests = [
    ['MEASURED','FLAG','All gates measured'],
    ['PARTIAL','UNAVAILABLE','Incomplete gate data'],
    ['PARTIAL','UNVERIFIED','Incomplete gate data'],
    ['MEASURED','UNAVAILABLE','Incomplete gate data'],
    ['UNAVAILABLE','UNAVAILABLE','Gate data unavailable']
  ];
  for (const [state,verdict,expected] of tests) {
    current={state,gates:[gate('volatility_regime','PASS'),gate('tape_vs_candle_drift','FLAG'),gate('estate_model_verdict',verdict)],doctrine:'test'};
    await loadGates();
    assert(nodes.gates.textContent.startsWith(expected));
    assert(nodes.gates.textContent.includes('Plain <b>text</b>'));
    assert(nodes.gates.textContent.includes('<i>value</i>'));
    assert.equal(nodes.doctrine.textContent,'test');
  }
  current={gates:[]};
  await loadGates();
  assert(nodes.gates.textContent.includes('UNAVAILABLE'));
  assert.equal(nodes.doctrine.textContent,'');
  console.log('Six offline DOM fixtures passed. No browser start, model calls or network.');
}
verify().catch(error=>{console.error(error);process.exitCode=1;});

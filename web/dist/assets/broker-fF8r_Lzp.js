import{c as a,g as c,av as r,s as o}from"./index-DACjBHsh.js";/**
 * @license lucide-react v0.522.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const n=[["path",{d:"M17 21v-2a1 1 0 0 1-1-1v-1a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v1a1 1 0 0 1-1 1",key:"10bnsj"}],["path",{d:"M19 15V6.5a1 1 0 0 0-7 0v11a1 1 0 0 1-7 0V9",key:"1eqmu1"}],["path",{d:"M21 21v-2h-4",key:"14zm7j"}],["path",{d:"M3 5h4V3",key:"z442eg"}],["path",{d:"M7 5a1 1 0 0 1 1 1v1a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a1 1 0 0 1 1-1V3",key:"ebdjd7"}]],b=a("cable",n),d=e=>c("/broker",e),h=(e,s)=>o("POST","/broker/connect",{host:e,apikey:s}),v=()=>o("POST","/broker/test"),S=()=>o("POST","/broker/disconnect"),O=e=>o("POST","/broker/settings",e),y=(e,s,t)=>(r(e),o("POST","/broker/order",{pair:e,side:s,lots:t})),P=e=>(r(e),o("POST","/broker/close",{pair:e}));export{b as C,P as a,y as b,h as c,S as d,d as f,O as s,v as t};

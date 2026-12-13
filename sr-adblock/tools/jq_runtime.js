/* jq 子集运行时（内联进每个生成的 SR 脚本）
   用法: var run = JQRT.make(<AST>); var out = run(inputObj);
   ！注意：文件体积直接决定手机端脚本体积，改动后请跑 tools/test_equiv.py */
var JQRT = (function () {
  function isObj(v) { return v !== null && typeof v === 'object' && !Array.isArray(v); }
  function truthy(v) { return v !== false && v !== null && v !== undefined; }
  function eq(a, b) {
    if (a === b) return true;
    if (a === null || b === null || a === undefined || b === undefined) return a === b;
    if (typeof a !== typeof b) return false;
    if (Array.isArray(a) !== Array.isArray(b)) return false;
    if (Array.isArray(a)) {
      if (a.length !== b.length) return false;
      for (var i = 0; i < a.length; i++) if (!eq(a[i], b[i])) return false;
      return true;
    }
    if (typeof a === 'object') {
      var ka = Object.keys(a).sort(), kb = Object.keys(b).sort();
      if (ka.length !== kb.length) return false;
      for (var j = 0; j < ka.length; j++) {
        if (ka[j] !== kb[j]) return false;
        if (!eq(a[ka[j]], b[kb[j]])) return false;
      }
      return true;
    }
    return a === b;
  }
  function clone(o) { return o === undefined ? null : JSON.parse(JSON.stringify(o)); }
  // jq 的路径类型检查：数组只能用数字下标，对象只能用字符串键
  function check_path_types(v, p, op) {
    var cur = v;
    for (var i = 0; i < p.length; i++) {
      var k = p[i];
      if (cur === null || cur === undefined) return;
      if (Array.isArray(cur)) {
        if (typeof k !== 'number') throw new Error(op + ': index');
      } else if (isObj(cur)) {
        if (typeof k !== 'string') throw new Error(op + ': index');
      } else {
        throw new Error(op + ': index');
      }
      cur = cur[k];
    }
  }

  function gp(v, p) {
    for (var i = 0; i < p.length; i++) {
      if (v === null || v === undefined) return null;
      var k = p[i];
      if (typeof k === 'number' && Array.isArray(v) && k < 0) k = v.length + k;
      v = v[k];
    }
    return v === undefined ? null : v;
  }
  function sp(v, p, x) {
    if (!p.length) return x;
    var k = p[0], base = (v === null || v === undefined) ? (typeof k === 'number' ? [] : {}) : clone(v);
    if (typeof base !== 'object') base = typeof k === 'number' ? [] : {};
    base[k] = sp(base[k] === undefined ? null : base[k], p.slice(1), x);
    return base;
  }
  function dp(v, p) {
    if (!p.length) return null;
    var base = clone(v);
    if (base === null || typeof base !== 'object') return base;
    if (p.length === 1) {
      if (Array.isArray(base)) base.splice(p[0], 1); else delete base[p[0]];
      return base;
    }
    var k = p[0];
    if (base[k] === undefined) return base;
    base[k] = dp(base[k], p.slice(1));
    return base;
  }
  function jqadd(a, b) {
    if (a === null || a === undefined) return b;
    if (b === null || b === undefined) return a;
    if (typeof a === 'number' && typeof b === 'number') return a + b;
    if (typeof a === 'string' && typeof b === 'string') return a + b;
    if (Array.isArray(a) && Array.isArray(b)) return a.concat(b);
    if (isObj(a) && isObj(b)) {
      var r = clone(a);
      Object.keys(b).forEach(function (k) { r[k] = b[k]; });
      return r;
    }
    throw new Error('add: type mismatch');
  }
  function cmpv(a, b) {
    function rank(x) {
      if (x === null) return 0; if (x === false) return 1; if (x === true) return 2;
      if (typeof x === 'number') return 3; if (typeof x === 'string') return 4;
      if (Array.isArray(x)) return 5; return 6;
    }
    if (rank(a) !== rank(b)) return rank(a) - rank(b);
    if (typeof a === 'number' || typeof a === 'string') return a < b ? -1 : (a > b ? 1 : 0);
    if (Array.isArray(a)) {
      var n = Math.min(a.length, b.length);
      for (var i = 0; i < n; i++) { var c = cmpv(a[i], b[i]); if (c) return c; }
      return a.length - b.length;
    }
    var ka = Object.keys(a).sort(), kb = Object.keys(b).sort();
    var m = Math.min(ka.length, kb.length);
    for (var j = 0; j < m; j++) {
      if (ka[j] !== kb[j]) return ka[j] < kb[j] ? -1 : 1;
      var c2 = cmpv(a[ka[j]], b[kb[j]]); if (c2) return c2;
    }
    return ka.length - kb.length;
  }

  function make(AST) {
    function pths(n, v, last) {
      switch (n.t) {
        case 'id': return [[]];
        case 'field':
          // 最后一级允许父级为任意类型（= 赋值会覆盖），中间一级必须是对象
          if (v !== null && v !== undefined && !isObj(v)) throw new Error('badpath');
          return [[n.n]];
        case 'index': {
          var ix0 = ev(n.e, v)[0];
          if (v !== null && v !== undefined) {
            if (Array.isArray(v) && typeof ix0 !== 'number') throw new Error('badpath');
            else if (isObj(v) && typeof ix0 === 'number') throw new Error('badpath');
            else if (!Array.isArray(v) && !isObj(v)) throw new Error('badpath');
          }
          return [[ix0]];
        }
        case 'iter': {
          var r = [];
          if (Array.isArray(v)) { for (var i = 0; i < v.length; i++) r.push([i]); }
          else if (isObj(v)) { for (var k in v) r.push([k]); }
          else throw new Error('iter');
          return r;
        }
        case 'opt': try { return pths(n.e, v, last); } catch (e) { return []; }
        case 'pipe': {
          var out = [], lp = pths(n.l, v, false);
          for (var i2 = 0; i2 < lp.length; i2++) {
            var sv = gp(v, lp[i2]), rp = pths(n.r, sv, last);
            for (var j = 0; j < rp.length; j++) out.push(lp[i2].concat(rp[j]));
          }
          return out;
        }
        case 'comma': return pths(n.l, v, last).concat(pths(n.r, v, last));
        default: throw new Error('badpath');
      }
    }

    // 路径模式求值（jq 的 path() 语义）：返回相对于 v 的具体路径列表。
    // pths 只认「简单路径」（.a / .a[0] / .a[] / .a? / .a,.b），
    // 认不了「带过滤器的路径」如 .items[] | select(.category == "group")。
    // 上游 2026-12 版新增了这种写法（del 删广告卡片），不支持会在差分测试里判 FAIL。
    function pathEval(n, v) {
      switch (n.t) {
        case 'id': return [[]];
        case 'field':
          if (v !== null && v !== undefined && !isObj(v)) throw new Error('badpath');
          return [[n.n]];
        case 'index': {
          var ix = ev(n.e, v)[0];
          if (v !== null && v !== undefined) {
            if (Array.isArray(v) && typeof ix !== 'number') throw new Error('badpath');
            if (isObj(v) && typeof ix === 'number') throw new Error('badpath');
          }
          return [[ix]];
        }
        case 'iter': {
          var r = [];
          if (Array.isArray(v)) { for (var i = 0; i < v.length; i++) r.push([i]); }
          else if (isObj(v)) { for (var k in v) r.push([k]); }
          else throw new Error('iter');
          return r;
        }
        case 'opt': return pathEval(n.e, v);
        case 'comma': return pathEval(n.l, v).concat(pathEval(n.r, v));
        case 'pipe': {
          var lp = pathEval(n.l, v);
          // 右侧是 select(...)：在路径模式下它筛选「左侧产生的路径」，而不是筛选值
          if (n.r && n.r.t === 'call' && n.r.f === 'select') {
            var cond = n.r.args[0], res = [];
            for (var i2 = 0; i2 < lp.length; i2++) {
              if (truthy(ev(cond, gp(v, lp[i2]))[0])) res.push(lp[i2]);
            }
            return res;
          }
          var out = [], base = lp;
          for (var i3 = 0; i3 < base.length; i3++) {
            var sv = gp(v, base[i3]), rp = pathEval(n.r, sv);
            for (var j = 0; j < rp.length; j++) out.push(base[i3].concat(rp[j]));
          }
          return out;
        }
        default: throw new Error('badpath');
      }
    }

    function bin(n, v) {
      var op = n.op;
      if (op === 'and') return [truthy(ev(n.l, v)[0]) && truthy(ev(n.r, v)[0])];
      if (op === 'or') return [truthy(ev(n.l, v)[0]) || truthy(ev(n.r, v)[0])];
      var a = ev(n.l, v)[0], b = ev(n.r, v)[0];
      switch (op) {
        case '==': return [eq(a, b)];
        case '!=': return [!eq(a, b)];
        case '<': return [cmpv(a, b) < 0];
        case '>': return [cmpv(a, b) > 0];
        case '<=': return [cmpv(a, b) <= 0];
        case '>=': return [cmpv(a, b) >= 0];
        case '+':
          if (a === null) return [b];
          if (b === null) return [a];
          if (typeof a === 'number' && typeof b === 'number') return [a + b];
          if (typeof a === 'string' && typeof b === 'string') return [a + b];
          if (Array.isArray(a) && Array.isArray(b)) return [a.concat(b)];
          if (isObj(a) && isObj(b)) { var c = clone(a); for (var k in b) c[k] = b[k]; return [c]; }
          throw new Error('add');
        case '-':
          if (typeof a !== 'number' || typeof b !== 'number') throw new Error('sub');
          return [a - b];
        case '*':
          // jq：string * number = 重复；其余必须都是 number
          if (typeof a === 'string' && typeof b === 'number') return [b <= 0 ? '' : new Array(b + 1).join(a)];
          if (typeof b === 'string' && typeof a === 'number') return [a <= 0 ? '' : new Array(a + 1).join(b)];
          if (typeof a !== 'number' || typeof b !== 'number') throw new Error('mul');
          return [a * b];
        case '/':
          if (typeof a !== 'number' || typeof b !== 'number') throw new Error('div');
          if (b === 0) throw new Error('div-zero');
          return [Math.trunc(a / b) === a / b ? a / b : a / b];
        case '%':
          if (typeof a !== 'number' || typeof b !== 'number') throw new Error('mod');
          if (b === 0) throw new Error('mod-zero');
          return [a % b];
      }
      throw new Error('op ' + op);
    }

    function call(n, v) {
      var f = n.f, A = n.args;
      var av = function (i) { return ev(A[i], v)[0]; };
      switch (f) {
        case 'length':
          if (v === null) return [0];
          if (typeof v === 'string' || Array.isArray(v)) return [v.length];
          if (isObj(v)) return [Object.keys(v).length];
          if (typeof v === 'number') return [Math.abs(v)];
          throw new Error('length');
        case 'keys': {
          if (v === null || v === undefined) throw new Error('keys');
          if (Array.isArray(v)) return [v.map(function (_, i) { return i; })];
          if (isObj(v)) return [Object.keys(v)];
          throw new Error('keys');
        }
        case 'empty': return [];
        case 'not': return [!truthy(v)];
        case 'type': return [v === null ? 'null' : Array.isArray(v) ? 'array' : typeof v === 'object' ? 'object' : typeof v];
        case 'tostring': return [typeof v === 'string' ? v : JSON.stringify(v)];
        case 'tonumber': {
          if (typeof v === 'number') return [v];
          if (typeof v === 'string' && /^-?\d+(\.\d+)?([eE][-+]?\d+)?$/.test(v.trim())) return [Number(v)];
          throw new Error('tonumber');
        }
        case 'tojson': return [JSON.stringify(v)];
        case 'fromjson': {
          if (typeof v !== 'string') throw new Error('fromjson');
          return [JSON.parse(v)];
        }
        case 'add': {
          if (v === null || v === undefined) throw new Error('add');
          if (Array.isArray(v)) return [v.reduce(function (a, b) { return jqadd(a, b); }, null)];
          if (isObj(v)) {
            var ks = Object.keys(v);
            if (!ks.length) return [null];
            return [ks.map(function (k) { return v[k]; })
                         .reduce(function (a, b) { return jqadd(a, b); }, null)];
          }
          throw new Error('add');
        }
        case 'sort': return [clone(v).sort(cmpv)];
        case 'unique': { var s = clone(v).sort(cmpv), u = []; s.forEach(function (x) { if (!u.length || !eq(u[u.length - 1], x)) u.push(x); }); return [u]; }
        case 'reverse': {
          if (v === null || v === undefined) return [[]];
          if (!Array.isArray(v)) throw new Error('index');
          return [clone(v).reverse()];
        }
        case 'first': {
          if (v === null || v === undefined) return [null];
          if (!Array.isArray(v)) throw new Error('index');
          return [v.length ? v[0] : null];
        }
        case 'last': {
          if (v === null || v === undefined) return [null];
          if (!Array.isArray(v)) throw new Error('index');
          return [v.length ? v[v.length - 1] : null];
        }
        case 'min': {
          if (!Array.isArray(v)) throw new Error('min');
          var mn = clone(v).sort(cmpv);
          return [mn.length ? mn[0] : null];
        }
        case 'max': {
          if (!Array.isArray(v)) throw new Error('max');
          var t = clone(v).sort(cmpv);
          return [t.length ? t[t.length - 1] : null];
        }
        case 'map': {
          var o = [];
          if (Array.isArray(v)) { v.forEach(function (x) { o = o.concat(ev(A[0], x)); }); }
          else if (isObj(v)) { Object.keys(v).forEach(function (k) { o = o.concat(ev(A[0], v[k])); }); }
          else throw new Error('map');
          return [o];
        }
        case 'select': {
          var _so = [];
          ev(A[0], v).forEach(function (x) { if (truthy(x)) _so.push(v); });
          return _so;
        }
        case 'del': {
          var ps, out = v;
          try {
            ps = pths(A[0], v, true);
          } catch (e) {
            // 带过滤器的路径（如 .items[] | select(...)）→ 路径模式求值
            ps = pathEval(A[0], v);
          }
          // 同一父级下的数组下标必须降序删，否则前一次删除会让后一次错位
          ps.sort(function (a, b) {
            var n = Math.min(a.length, b.length);
            for (var i = 0; i < n; i++) {
              if (a[i] !== b[i]) {
                return (typeof a[i] === 'number' && typeof b[i] === 'number')
                  ? b[i] - a[i] : (a[i] < b[i] ? -1 : 1);
              }
            }
            return b.length - a.length;
          });
          ps.forEach(function (p) { out = dp(out, p); });
          return [out];
        }
        case 'delpaths': {
          var pl = av(0) || [], out2 = v;
          pl.forEach(function (p) { check_path_types(out2, p, 'delpaths'); });
          pl.slice().sort(function (a, b) { return b.length - a.length; });
          pl.forEach(function (p) { out2 = dp(out2, p); });
          return [out2];
        }
        case 'has': {
          var hk = av(0);
          if (v === null || v === undefined) return [false];
          if (Array.isArray(v)) { if (typeof hk !== 'number') throw new Error('has'); return [Object.prototype.hasOwnProperty.call(v, hk)]; }
          if (isObj(v)) { if (typeof hk !== 'string') throw new Error('has'); return [Object.prototype.hasOwnProperty.call(v, hk)]; }
          throw new Error('has');
        }
        case 'getpath': {
          var pth = av(0) || [], cur = v;
          for (var gi = 0; gi < pth.length; gi++) {
            if (cur === null || cur === undefined) return [null];
            var kk = pth[gi];
            if (Array.isArray(cur)) {
              if (typeof kk !== 'number') throw new Error('index');
              cur = cur[kk];
            } else if (isObj(cur)) {
              if (typeof kk !== 'string') throw new Error('index');
              cur = cur[kk];
            } else throw new Error('index');
          }
          return [cur === undefined ? null : cur];
        }
        case 'setpath': {
          var spath = av(0) || [];
          check_path_types(v, spath, 'setpath');
          return [sp(v, spath, av(1))];
        }
        case 'with_entries': {
          var ent;
          // jq：空数组返回 {}，非空数组报错（Cannot use number as object key）
          if (Array.isArray(v)) { if (v.length) throw new Error('with_entries: array'); ent = []; }
          else if (isObj(v)) ent = Object.keys(v).map(function (k) { return { key: k, value: v[k] }; });
          else throw new Error('with_entries');
          var m = [];
          ent.forEach(function (e) { m = m.concat(ev(A[0], e)); });
          var r = {};
          m.forEach(function (e) { if (e && e.key !== undefined) r[e.key] = e.value; });
          return [r];
        }
        case 'IN': { var vals = ev(A[0], v); return [vals.some(function (x) { return eq(x, v); })]; }
        case 'test': {
          if (typeof v !== 'string') throw new Error('test');
          var _fl = A.length > 1 ? String(av(1)).replace(/[^gimsuy]/g, '') : '';
          return [new RegExp(String(av(0)), _fl).test(v)];
        }
        case 'startswith': if (typeof v !== 'string' || typeof av(0) !== 'string') throw new Error('startswith'); return [v.indexOf(av(0)) === 0];
        case 'endswith': if (typeof v !== 'string' || typeof av(0) !== 'string') throw new Error('endswith'); return [v.indexOf(av(0), v.length - String(av(0)).length) !== -1];
        case 'contains': {
          var o = av(0);
          if (typeof v === 'string' && typeof o === 'string') return [v.indexOf(o) !== -1];
          if (Array.isArray(v) && Array.isArray(o)) {
            return [o.every(function (y) { return v.some(function (x) { return eq(x, y); }); })];
          }
          if (isObj(v) && isObj(o)) {
            return [Object.keys(o).every(function (k) { return Object.prototype.hasOwnProperty.call(v, k) && eq(v[k], o[k]); })];
          }
          throw new Error('contains');
        }
        case 'split': {
          var sep = av(0);
          if (typeof v !== 'string' || typeof sep !== 'string') throw new Error('split');
          return [v.split(sep)];
        }
        case 'join': {
          // jq 1.6：对象按值迭代；元素是数组/对象时报错；标量转字符串
          if (v === null || v === undefined) throw new Error('join');
          var arr = Array.isArray(v) ? v : (isObj(v) ? Object.keys(v).map(function (k) { return v[k]; }) : null);
          if (arr === null) throw new Error('join');
          var sep = av(0);
          var parts = arr.map(function (x) {
            if (Array.isArray(x) || isObj(x)) throw new Error('join');
            if (x === null || x === undefined) return '';
            return typeof x === 'string' ? x : String(x);
          });
          return [parts.join(sep)];
        }
        case 'recurse': {
          var acc = [];
          (function walk(x) { acc.push(clone(x)); if (Array.isArray(x)) x.forEach(walk); else if (isObj(x)) Object.keys(x).forEach(function (k) { walk(x[k]); }); })(v);
          return acc;
        }
        case 'error': {
          // jq: error 无参 → 错误值 = 当前输入；error(x) → 错误值 = x
          var val = A.length ? ev(A[0], v)[0] : v;
          var e = new Error(typeof val === 'string' ? val : JSON.stringify(val));
          e.jqValue = val;
          throw e;
        }
        case 'halt': throw new Error('halt');
      }
      throw new Error('fn ' + f);
    }

    function asg(n, v) {
      var ps = pths(n.l, v, true), out = v;
      if (n.op === '=') {
        var val = ev(n.r, v)[0];
        ps.forEach(function (p) { out = sp(out, p, clone(val)); });
        return [out];
      }
      ps.forEach(function (p) {
        var old = gp(out, p), rv = ev(n.r, old);
        if (!rv.length) { out = dp(out, p); return; }
        var nv = rv[0];
        if (n.op === '|=') out = sp(out, p, nv);
        else if (n.op === '+=') out = sp(out, p, jqadd(old === undefined ? null : old, nv));
        else if (n.op === '-=') {
          if (typeof old !== 'number' || typeof nv !== 'number') throw new Error('sub');
          out = sp(out, p, old - nv);
        }
        else if (n.op === '*=') out = sp(out, p, old * nv);
        else if (n.op === '/=') out = sp(out, p, old / nv);
      });
      return [out];
    }

    function ev(n, v) {
      switch (n.t) {
        case 'id': return [v];
        case 'lit': return [n.v];
        case 'field':
          if (v === null || v === undefined) return [null];
          if (!isObj(v)) throw new Error('field');
          return [v[n.n] === undefined ? null : v[n.n]];
        case 'index': {
          if (v === null || v === undefined) return [null];
          var ix = ev(n.e, v)[0];
          if (Array.isArray(v)) {
            if (typeof ix !== 'number') throw new Error('index');
            return [v[ix] === undefined ? null : v[ix]];
          }
          if (isObj(v)) {
            if (typeof ix !== 'string') throw new Error('index');
            return [v[ix] === undefined ? null : v[ix]];
          }
          throw new Error('index');
        }
        case 'iter': {
          if (Array.isArray(v)) return v.slice();
          if (isObj(v)) { var a = []; for (var k in v) a.push(v[k]); return a; }
          throw new Error('iter');
        }
        case 'opt': try { return ev(n.e, v); } catch (e) { return []; }
        case 'pipe': {
          var o = [];
          ev(n.l, v).forEach(function (x) { o = o.concat(ev(n.r, x)); });
          return o;
        }
        case 'comma': return ev(n.l, v).concat(ev(n.r, v));
        case 'alt': { var l = ev(n.l, v).filter(truthy); return l.length ? l : ev(n.r, v); }
        case 'un': {
          var x = ev(n.e, v)[0];
          if (n.op === 'not') return [!truthy(x)];
          if (typeof x !== 'number') throw new Error('neg');
          return [-x];
        }
        case 'bin': return bin(n, v);
        case 'if': { var c = ev(n.c, v)[0]; return truthy(c) ? ev(n.a, v) : (n.b ? ev(n.b, v) : [v]); }
        case 'arr': return n.e ? [ev(n.e, v)] : [[]];
        case 'obj': {
          var res = [{}];
          n.pairs.forEach(function (pr) {
            var ks = ev(pr[0], v), vs = ev(pr[1], v), nr = [];
            res.forEach(function (o) {
              ks.forEach(function (kk) {
                vs.forEach(function (vv) { var c = clone(o); c[kk] = clone(vv); nr.push(c); });
              });
            });
            res = nr;
          });
          return res;
        }
        case 'assign': return asg(n, v);
        case 'try':
          try { return ev(n.e, v); }
          catch (e) {
            if (!n.c) return [];
            // jq：catch 处理器收到的是错误值（非字符串时即原值）
            var val = (e && e.jqValue !== undefined) ? e.jqValue
                    : ((e && e.message !== undefined) ? String(e.message) : String(e));
            return ev(n.c, val);
          }
        case 'call': return call(n, v);
      }
      throw new Error('node ' + n.t);
    }

    return function (input) { return ev(AST, input); };
  }
  return { make: make };
})();
if (typeof module !== 'undefined') module.exports = JQRT;

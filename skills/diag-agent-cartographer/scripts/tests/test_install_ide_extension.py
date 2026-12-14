import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = SKILL_ROOT.parents[1]
INSTALL_SCRIPT = SKILL_ROOT / "scripts" / "install_ide_extension.py"
EXT_DIR = SKILL_ROOT / "resources" / "ide-extension"
PREVIEW_JS = EXT_DIR / "preview-svg-links.js"
EXTENSION_JS = EXT_DIR / "extension.js"
PACKAGE_JSON = EXT_DIR / "package.json"

MACOS_JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/Current/Helpers/jsc")


def load_installer():
    spec = importlib.util.spec_from_file_location("install_ide_extension", INSTALL_SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


install_ide_extension = load_installer()


def find_working_js_engines() -> list[tuple[str, str]]:
    """Return list of (kind, binary_path) for working headless JS engines ('node' and/or 'jsc')."""
    engines: list[tuple[str, str]] = []
    node_bin = shutil.which("node")
    if node_bin:
        try:
            probe = subprocess.run([node_bin, "-e", "1+1"], capture_output=True, text=True, timeout=5)
            if probe.returncode == 0:
                engines.append(("node", node_bin))
        except OSError:
            pass

    jsc_candidates = [shutil.which("jsc"), str(MACOS_JSC) if MACOS_JSC.is_file() else None]
    seen: set[str] = set()
    for cand in jsc_candidates:
        if not cand or cand in seen:
            continue
        seen.add(cand)
        try:
            probe = subprocess.run([cand, "-e", "1+1"], capture_output=True, text=True, timeout=5)
            if probe.returncode == 0:
                engines.append(("jsc", cand))
                break
        except OSError:
            pass

    return engines


PREVIEW_HARNESS_JS = r"""
(function () {
  'use strict';

  var XLINK_NS = 'http://www.w3.org/1999/xlink';

  function assert(cond, msg) {
    if (!cond) {
      throw new Error('Assertion failed: ' + msg);
    }
  }

  function assertEq(actual, expected, msg) {
    if (actual !== expected) {
      throw new Error(msg + ' — expected ' + JSON.stringify(expected) + ', got ' + JSON.stringify(actual));
    }
  }

  function MockMouseEvent(type, init) {
    init = init || {};
    this.type = type;
    this.bubbles = Boolean(init.bubbles);
    this.cancelable = Boolean(init.cancelable);
    this.isTrusted = Boolean(init.isTrusted);
    this.defaultPrevented = false;
    this._propagationStopped = false;
    this._immediateStopped = false;
    this.target = null;
  }
  MockMouseEvent.prototype.preventDefault = function () {
    if (this.cancelable) {
      this.defaultPrevented = true;
    }
  };
  MockMouseEvent.prototype.stopPropagation = function () {
    this._propagationStopped = true;
  };
  MockMouseEvent.prototype.stopImmediatePropagation = function () {
    this._propagationStopped = true;
    this._immediateStopped = true;
  };

  function createDomEnvironment() {
    var observers = [];

    function MockMutationObserver(cb) {
      this._cb = cb;
      this.disconnected = false;
      this.options = null;
      observers.push(this);
    }
    MockMutationObserver.prototype.observe = function (_target, opts) {
      this.options = opts || null;
    };
    MockMutationObserver.prototype.disconnect = function () {
      this.disconnected = true;
    };

    function createEventTargetMixin(obj) {
      obj._listeners = { capture: {}, bubble: {} };
      obj.addEventListener = function (type, fn, useCapture) {
        var bucket = useCapture ? obj._listeners.capture : obj._listeners.bubble;
        if (!bucket[type]) {
          bucket[type] = [];
        }
        if (bucket[type].indexOf(fn) < 0) {
          bucket[type].push(fn);
        }
      };
      obj.removeEventListener = function (type, fn, useCapture) {
        var bucket = useCapture ? obj._listeners.capture : obj._listeners.bubble;
        if (!bucket[type]) {
          return;
        }
        var idx = bucket[type].indexOf(fn);
        if (idx >= 0) {
          bucket[type].splice(idx, 1);
        }
      };
      obj._invokeListeners = function (type, event, capturePhase) {
        var bucket = capturePhase ? obj._listeners.capture : obj._listeners.bubble;
        var list = (bucket[type] || []).slice();
        for (var i = 0; i < list.length; i++) {
          list[i].call(obj, event);
          if (event._immediateStopped) {
            break;
          }
        }
      };
    }

    var win = { MouseEvent: MockMouseEvent, MutationObserver: MockMutationObserver };
    createEventTargetMixin(win);

    function createNode(localName, isSvg, ownerDoc) {
      var el = {
        nodeType: 1,
        localName: localName,
        tagName: isSvg ? localName : localName.toUpperCase(),
        ownerDocument: ownerDoc,
        parentNode: null,
        parentElement: null,
        children: [],
        style: {},
        _attrs: {},
        _nsAttrs: {},
        _removedNsCalls: [],
        _scrollCalls: [],
        contentDocument: null,
      };
      createEventTargetMixin(el);

      el.setAttribute = function (k, v) {
        el._attrs[k] = String(v);
      };
      el.getAttribute = function (k) {
        return Object.prototype.hasOwnProperty.call(el._attrs, k) ? el._attrs[k] : null;
      };
      el.hasAttribute = function (k) {
        return Object.prototype.hasOwnProperty.call(el._attrs, k);
      };
      el.removeAttribute = function (k) {
        delete el._attrs[k];
      };
      el.setAttributeNS = function (ns, qname, v) {
        var local = qname.indexOf(':') >= 0 ? qname.split(':')[1] : qname;
        if (!el._nsAttrs[ns]) {
          el._nsAttrs[ns] = {};
        }
        el._nsAttrs[ns][local] = String(v);
        el._attrs[qname] = String(v);
      };
      el.getAttributeNS = function (ns, local) {
        if (el._nsAttrs[ns] && Object.prototype.hasOwnProperty.call(el._nsAttrs[ns], local)) {
          return el._nsAttrs[ns][local];
        }
        return null;
      };
      el.removeAttributeNS = function (ns, local) {
        el._removedNsCalls.push({ ns: ns, local: local });
        if (el._nsAttrs[ns]) {
          delete el._nsAttrs[ns][local];
        }
        delete el._attrs['xlink:' + local];
      };
      el.appendChild = function (child) {
        if (child.parentNode) {
          child.parentNode.removeChild(child);
        }
        child.parentNode = el;
        child.parentElement = el;
        el.children.push(child);
        return child;
      };
      el.removeChild = function (child) {
        var idx = el.children.indexOf(child);
        if (idx >= 0) {
          el.children.splice(idx, 1);
          child.parentNode = null;
          child.parentElement = null;
        }
        return child;
      };
      el.scrollIntoView = function (opts) {
        el._scrollCalls.push(opts || {});
      };

      function walkDescendants(rootNode, visitor) {
        for (var i = 0; i < rootNode.children.length; i++) {
          var ch = rootNode.children[i];
          visitor(ch);
          walkDescendants(ch, visitor);
        }
      }

      function hasSvgAncestor(node) {
        var cur = node.parentElement;
        while (cur) {
          if (cur.localName === 'svg') {
            return true;
          }
          cur = cur.parentElement;
        }
        return false;
      }

      el.querySelectorAll = function (selector) {
        if (selector.indexOf('[*|') >= 0) {
          throw new SyntaxError('Disallowed CSS namespace wildcard selector: ' + selector);
        }
        var results = [];
        walkDescendants(el, function (cand) {
          if (selector === 'svg a') {
            if (cand.localName === 'a' && hasSvgAncestor(cand)) {
              results.push(cand);
            }
          } else if (selector === 'object') {
            if (cand.localName === 'object') {
              results.push(cand);
            }
          } else if (selector === 'base[href]') {
            if (cand.localName === 'base' && cand.hasAttribute('href')) {
              results.push(cand);
            }
          } else if (selector === '[data-bmad-svg-proxy="true"]') {
            if (cand.getAttribute('data-bmad-svg-proxy') === 'true') {
              results.push(cand);
            }
          }
        });
        return results;
      };

      el.querySelector = function (selector) {
        var all = el.querySelectorAll(selector);
        return all.length > 0 ? all[0] : null;
      };

      el.dispatchEvent = function (event) {
        event.target = el;
        var chain = [];
        var cur = el.parentElement;
        while (cur) {
          chain.push(cur);
          cur = cur.parentElement;
        }
        var targets = [ownerDoc.defaultView, ownerDoc].concat(chain.slice().reverse());

        for (var i = 0; i < targets.length; i++) {
          if (targets[i] && targets[i]._invokeListeners) {
            targets[i]._invokeListeners(event.type, event, true);
            if (event._propagationStopped) {
              return !event.defaultPrevented;
            }
          }
        }

        el._invokeListeners(event.type, event, true);
        if (event._propagationStopped) {
          return !event.defaultPrevented;
        }
        el._invokeListeners(event.type, event, false);
        if (event._propagationStopped) {
          return !event.defaultPrevented;
        }

        var bubbleTargets = chain.concat([ownerDoc, ownerDoc.defaultView]);
        for (var j = 0; j < bubbleTargets.length; j++) {
          if (bubbleTargets[j] && bubbleTargets[j]._invokeListeners) {
            bubbleTargets[j]._invokeListeners(event.type, event, false);
            if (event._propagationStopped) {
              return !event.defaultPrevented;
            }
          }
        }
        return !event.defaultPrevented;
      };

      return el;
    }

    var doc = {
      readyState: 'complete',
      defaultView: win,
    };
    createEventTargetMixin(doc);
    doc.createElement = function (name) {
      return createNode(String(name).toLowerCase(), false, doc);
    };
    doc.createSvgElement = function (name) {
      return createNode(String(name).toLowerCase(), true, doc);
    };
    doc.documentElement = doc.createElement('html');
    doc.head = doc.createElement('head');
    doc.body = doc.createElement('body');
    doc.documentElement.appendChild(doc.head);
    doc.documentElement.appendChild(doc.body);

    doc.querySelectorAll = function (sel) {
      return doc.documentElement.querySelectorAll(sel);
    };
    doc.querySelector = function (sel) {
      return doc.documentElement.querySelector(sel);
    };
    doc.getElementById = function (id) {
      var found = null;
      function search(node) {
        if (found) {
          return;
        }
        if (node.getAttribute && node.getAttribute('id') === id) {
          found = node;
          return;
        }
        for (var i = 0; i < node.children.length; i++) {
          search(node.children[i]);
        }
      }
      search(doc.documentElement);
      return found;
    };

    var openedLinks = [];
    var throwOnOpenLink = false;

    // Simulate VS Code's Markdown Preview click listener (only matches HTML 'A', never SVG 'a').
    win.addEventListener(
      'click',
      function (event) {
        var node = event.target;
        while (node) {
          if (node.tagName === 'A') {
            event.preventDefault();
            if (throwOnOpenLink) {
              throw new Error('Simulated host listener failure');
            }
            openedLinks.push({
              href: node.getAttribute('href'),
              dataHref: node.getAttribute('data-href'),
              isTrusted: event.isTrusted,
              proxyAttr: node.getAttribute('data-bmad-svg-proxy'),
            });
            return;
          }
          node = node.parentElement;
        }
      },
      false
    );

    return {
      win: win,
      doc: doc,
      openedLinks: openedLinks,
      setThrowOnOpenLink: function (flag) {
        throwOnOpenLink = flag;
      },
      triggerMutation: function () {
        for (var i = 0; i < observers.length; i++) {
          if (!observers[i].disconnected) {
            observers[i]._cb([]);
          }
        }
      },
      getObservers: function () {
        return observers;
      },
      createSubSvgDocument: function () {
        var subWin = { MouseEvent: MockMouseEvent };
        createEventTargetMixin(subWin);
        var subDoc = { defaultView: subWin };
        createEventTargetMixin(subDoc);
        subDoc.createSvgElement = function (n) {
          return createNode(String(n).toLowerCase(), true, subDoc);
        };
        var rootSvg = subDoc.createSvgElement('svg');
        subDoc.documentElement = rootSvg;
        subDoc.querySelectorAll = function (sel) {
          if (sel === 'svg a') {
            var res = [];
            function walk(node) {
              for (var k = 0; k < node.children.length; k++) {
                var c = node.children[k];
                if (c.localName === 'a') {
                  res.push(c);
                }
                walk(c);
              }
            }
            walk(rootSvg);
            return res;
          }
          return rootSvg.querySelectorAll(sel);
        };
        return subDoc;
      },
    };
  }

  var api = globalThis.BmadPreviewSvgLinks;
  assert(api && typeof api.initPreviewSvgLinks === 'function', 'BmadPreviewSvgLinks API missing');

  // --- Row 1: Relative SVG link + finally cleanup on throw ---
  (function testRelativeAndFinallyCleanup() {
    var env = createDomEnvironment();
    var svg = env.doc.createSvgElement('svg');
    var a = env.doc.createSvgElement('a');
    a.setAttribute('href', '../../../src/foo.dart#L10');
    a.setAttribute('target', '_top');
    a.setAttributeNS(XLINK_NS, 'xlink:show', 'new');
    var label = env.doc.createSvgElement('text');
    a.appendChild(label);
    svg.appendChild(a);
    env.doc.body.appendChild(svg);

    api.initPreviewSvgLinks(env.win, env.doc);

    assertEq(a.getAttribute('target'), null, 'target attribute stripped on relative svg link');
    assertEq(a.getAttributeNS(XLINK_NS, 'show'), null, 'xlink:show stripped via removeAttributeNS');
    assert(
      a._removedNsCalls.some(function (c) {
        return c.ns === XLINK_NS && c.local === 'show';
      }),
      'removeAttributeNS called with XLink namespace and show'
    );

    var evt = new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true });
    label.dispatchEvent(evt);

    assert(evt.defaultPrevented, 'SVG click defaultPrevented');
    assert(evt._propagationStopped, 'SVG click propagation stopped');
    assertEq(env.openedLinks.length, 1, 'Proxy openLink fired once');
    assertEq(env.openedLinks[0].href, '../../../src/foo.dart#L10', 'Relative href preserved');
    assertEq(env.openedLinks[0].dataHref, '../../../src/foo.dart#L10', 'Proxy anchor carries data-href');
    assertEq(env.openedLinks[0].isTrusted, false, 'Synthetic proxy MouseEvent must be untrusted');
    assertEq(env.openedLinks[0].proxyAttr, 'true', 'Proxy anchor carries data-bmad-svg-proxy="true"');
    assertEq(env.doc.querySelectorAll('[data-bmad-svg-proxy="true"]').length, 0, 'Proxy removed after click');

    // Verify finally cleanup when host listener throws
    env.setThrowOnOpenLink(true);
    var threw = false;
    try {
      label.dispatchEvent(new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true }));
    } catch (_) {
      threw = true;
    }
    assert(threw, 'Host error propagated');
    assertEq(
      env.doc.querySelectorAll('[data-bmad-svg-proxy="true"]').length,
      0,
      'Proxy removed in finally block even after error'
    );

    // Verify re-entry guard was also reset in finally
    env.setThrowOnOpenLink(false);
    label.dispatchEvent(new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true }));
    assertEq(env.openedLinks.length, 2, 'Subsequent click works after finally recovery');
  })();

  // --- Row 2: CDN URL recovery via #vscode-markdown-preview-data and <base href> fallback ---
  (function testCdnUrlRecoveryAndFallback() {
    var env = createDomEnvironment();
    var meta = env.doc.createElement('meta');
    meta.setAttribute('id', 'vscode-markdown-preview-data');
    meta.setAttribute('data-settings', JSON.stringify({ source: 'file:///ws/docs/sub/arch.md' }));
    env.doc.head.appendChild(meta);

    var svg = env.doc.createSvgElement('svg');
    var a = env.doc.createSvgElement('a');
    a.setAttribute('href', 'https://file+.vscode-resource.vscode-cdn.net/ws/src/foo.dart#L10');
    a.setAttribute('target', '_top');
    a.setAttributeNS(XLINK_NS, 'xlink:show', 'new');
    svg.appendChild(a);
    env.doc.body.appendChild(svg);

    api.initPreviewSvgLinks(env.win, env.doc);
    assertEq(a.getAttribute('target'), null, 'CDN link target stripped');

    a.dispatchEvent(new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true }));
    assertEq(env.openedLinks.length, 1, 'CDN link forwarded once');
    assertEq(env.openedLinks[0].href, '../../src/foo.dart#L10', 'CDN URL recovered via preview-data');

    // Corrupt preview-data and test <base href> fallback + vscode-webview-resource:
    meta.setAttribute('data-settings', '{not-valid-json');
    var base = env.doc.createElement('base');
    base.setAttribute('href', 'https://file+.vscode-resource.vscode-cdn.net/ws/docs/sub/arch.md');
    env.doc.head.appendChild(base);

    a.setAttribute('href', 'vscode-webview-resource://webview-id/file///ws/src/foo.dart#L10');
    a.dispatchEvent(new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true }));
    assertEq(env.openedLinks.length, 2, 'Fallback CDN link forwarded');
    assertEq(env.openedLinks[1].href, '../../src/foo.dart#L10', 'CDN URL recovered via <base href> fallback');

    // Single-slash Windows webview path (/file/c:/...)
    meta.setAttribute('data-settings', JSON.stringify({ source: 'file:///c%3A/ws/docs/sub/arch.md' }));
    a.setAttribute('href', 'vscode-webview-resource://webview-id/file/c:/ws/src/foo.dart#L10');
    a.dispatchEvent(new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true }));
    assertEq(env.openedLinks.length, 3, 'Single-slash Windows CDN link forwarded');
    assertEq(env.openedLinks[2].href, '../../src/foo.dart#L10', 'Single-slash /file/c:/ path stripped cleanly');
  })();

  // --- Row 3: Fragment (#section-slug and doc.md#section-slug on doc.md) + proxy fallback ---
  (function testFragmentScrollAndFallback() {
    var env = createDomEnvironment();
    var meta = env.doc.createElement('meta');
    meta.setAttribute('id', 'vscode-markdown-preview-data');
    meta.setAttribute('data-settings', JSON.stringify({ source: 'file:///ws/docs/doc.md' }));
    env.doc.head.appendChild(meta);

    var heading = env.doc.createElement('h2');
    heading.setAttribute('id', 'section-slug');
    env.doc.body.appendChild(heading);

    var svg = env.doc.createSvgElement('svg');
    var hashLink = env.doc.createSvgElement('a');
    hashLink.setAttribute('href', '#section-slug');
    var sameDocLink = env.doc.createSvgElement('a');
    sameDocLink.setAttribute('href', 'doc.md#section-slug');
    var missingFragLink = env.doc.createSvgElement('a');
    missingFragLink.setAttribute('href', '#missing-heading');
    svg.appendChild(hashLink);
    svg.appendChild(sameDocLink);
    svg.appendChild(missingFragLink);
    env.doc.body.appendChild(svg);

    api.initPreviewSvgLinks(env.win, env.doc);

    var e1 = new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true });
    hashLink.dispatchEvent(e1);
    assert(e1.defaultPrevented, '#section-slug click stopped');
    assertEq(heading._scrollCalls.length, 1, '#section-slug scrolled into view');
    assertEq(heading._scrollCalls[0].behavior, 'smooth', 'smooth scrollIntoView used');
    assertEq(env.openedLinks.length, 0, 'No proxy openLink when element exists');

    var e2 = new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true });
    sameDocLink.dispatchEvent(e2);
    assert(e2.defaultPrevented, 'doc.md#section-slug click stopped');
    assertEq(heading._scrollCalls.length, 2, 'doc.md#section-slug scrolled into view');
    assertEq(env.openedLinks.length, 0, 'No proxy openLink for same-doc heading');

    var e3 = new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true });
    missingFragLink.dispatchEvent(e3);
    assert(e3.defaultPrevented, 'Missing fragment click stopped');
    assertEq(env.openedLinks.length, 1, 'Missing fragment fell back to proxy');
    assertEq(env.openedLinks[0].href, '#missing-heading', 'Proxy received missing fragment href');
  })();

  // --- Row 4: External URLs remain completely untouched ---
  (function testExternalUntouched() {
    var env = createDomEnvironment();
    var externals = [
      'https://example.com',
      'http://example.com/docs',
      'mailto:arch@example.com',
      'vscode://file/ws/foo.md',
      'vscode-insiders://file/ws/foo.md',
    ];
    var svg = env.doc.createSvgElement('svg');
    var anchors = externals.map(function (url) {
      var a = env.doc.createSvgElement('a');
      a.setAttribute('href', url);
      a.setAttribute('target', '_top');
      a.setAttributeNS(XLINK_NS, 'xlink:show', 'new');
      svg.appendChild(a);
      return a;
    });
    env.doc.body.appendChild(svg);

    api.initPreviewSvgLinks(env.win, env.doc);

    for (var i = 0; i < anchors.length; i++) {
      var anchor = anchors[i];
      assertEq(anchor.getAttribute('target'), '_top', 'External target untouched for ' + externals[i]);
      assertEq(anchor.getAttributeNS(XLINK_NS, 'show'), 'new', 'External xlink:show untouched for ' + externals[i]);
      var evt = new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true });
      anchor.dispatchEvent(evt);
      assertEq(evt.defaultPrevented, false, 'External click not prevented for ' + externals[i]);
      assertEq(evt._propagationStopped, false, 'External click propagation not stopped for ' + externals[i]);
    }
    assertEq(env.openedLinks.length, 0, 'External links never forwarded to proxy');
  })();

  // --- MutationObserver (childList + attributes) and <object> embedded SVG + disconnect cleanup ---
  (function testMutationObserverAndObjectSvg() {
    var env = createDomEnvironment();
    var ctrl = api.initPreviewSvgLinks(env.win, env.doc);
    assert(ctrl && typeof ctrl.disconnect === 'function', 'Controller returned');
    assertEq(api.initPreviewSvgLinks(env.win, env.doc), ctrl, 'Re-init returns active controller');

    var obs = env.getObservers()[0];
    assert(obs && obs.options && obs.options.attributes === true, 'MutationObserver observes attributes: true');
    assert(
      obs.options.attributeFilter && obs.options.attributeFilter.indexOf('target') >= 0,
      'MutationObserver attributeFilter includes target'
    );

    var dynamicSvg = env.doc.createSvgElement('svg');
    var dynLink = env.doc.createSvgElement('a');
    dynLink.setAttribute('href', '../dyn.md#L4');
    dynLink.setAttribute('target', '_top');
    dynLink.setAttributeNS(XLINK_NS, 'xlink:show', 'new');
    dynamicSvg.appendChild(dynLink);
    env.doc.body.appendChild(dynamicSvg);
    env.triggerMutation();

    assertEq(dynLink.getAttribute('target'), null, 'MutationObserver sanitized dynamic SVG link');
    assertEq(dynLink.getAttributeNS(XLINK_NS, 'show'), null, 'MutationObserver stripped dynamic xlink:show');

    // Simulate morphdom restoring target/xlink:show attributes in place
    dynLink.setAttribute('target', '_top');
    dynLink.setAttributeNS(XLINK_NS, 'xlink:show', 'new');
    env.triggerMutation();
    assertEq(dynLink.getAttribute('target'), null, 'In-place restored target stripped');
    assertEq(dynLink.getAttributeNS(XLINK_NS, 'show'), null, 'In-place restored xlink:show stripped');

    var obj = env.doc.createElement('object');
    var subDoc = env.createSubSvgDocument();
    var objLink = subDoc.createSvgElement('a');
    objLink.setAttribute('href', '../from-object.md#L8');
    objLink.setAttribute('target', '_top');
    objLink.setAttributeNS(XLINK_NS, 'xlink:show', 'new');
    subDoc.documentElement.appendChild(objLink);
    obj.contentDocument = subDoc;
    env.doc.body.appendChild(obj);
    env.triggerMutation();

    assertEq(objLink.getAttribute('target'), null, '<object> SVG link target stripped');
    objLink.dispatchEvent(new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true }));
    assertEq(env.openedLinks.length, 1, '<object> SVG click forwarded to outer preview');
    assertEq(env.openedLinks[0].href, '../from-object.md#L8', '<object> relative href preserved');

    // Verify disconnect() detaches subDoc listeners and clears initializedContexts
    ctrl.disconnect();
    assert(obs.disconnected, 'Observer disconnected');
    objLink.dispatchEvent(new MockMouseEvent('click', { bubbles: true, cancelable: true, isTrusted: true }));
    assertEq(env.openedLinks.length, 1, 'Detached subDoc listener does not fire after disconnect()');

    var ctrl2 = api.initPreviewSvgLinks(env.win, env.doc);
    assert(ctrl2 && ctrl2 !== ctrl, 'Re-initializing after disconnect() creates fresh controller');
  })();

  if (typeof print === 'function' && typeof console === 'undefined') {
    print('PREVIEW_TESTS_OK');
  } else if (typeof console !== 'undefined') {
    console.log('PREVIEW_TESTS_OK');
  }
})();
"""


EXTENSION_PORTABLE_HARNESS_TEMPLATE = r"""
(function () {
  'use strict';

  var VFS = __VFS_JSON__;
  var WS_DIR = __WS_DIR_JSON__;

  function out(msg) {
    if (typeof console !== 'undefined' && console.log) {
      console.log(msg);
    } else if (typeof print === 'function') {
      print(msg);
    }
  }

  function fail(err) {
    var msg = err && err.stack ? err.stack : String(err);
    if (typeof console !== 'undefined' && console.error) {
      console.error(msg);
    } else if (typeof print === 'function') {
      print('ERROR: ' + msg);
    }
    if (typeof process !== 'undefined' && typeof process.exit === 'function') {
      process.exit(1);
    } else if (typeof quit === 'function') {
      quit(1);
    }
    throw err;
  }

  function assert(cond, msg) {
    if (!cond) {
      throw new Error('Assertion failed: ' + (msg || ''));
    }
  }

  function assertEq(actual, expected, msg) {
    if (actual !== expected) {
      throw new Error((msg || 'Mismatch') + ' — expected ' + JSON.stringify(expected) + ', got ' + JSON.stringify(actual));
    }
  }

  // Portable POSIX path + VFS-backed fs shim for jsc, or native require on node.
  function normalizePosix(p) {
    var isAbs = p.charAt(0) === '/';
    var parts = p.split('/');
    var stack = [];
    for (var i = 0; i < parts.length; i++) {
      var seg = parts[i];
      if (!seg || seg === '.') continue;
      if (seg === '..') {
        if (stack.length > 0 && stack[stack.length - 1] !== '..') stack.pop();
        else if (!isAbs) stack.push('..');
      } else {
        stack.push(seg);
      }
    }
    var joined = (isAbs ? '/' : '') + stack.join('/');
    return joined || (isAbs ? '/' : '.');
  }

  var posixPath = {
    normalize: normalizePosix,
    isAbsolute: function (p) {
      return typeof p === 'string' && p.charAt(0) === '/';
    },
    dirname: function (p) {
      var n = normalizePosix(p);
      var idx = n.lastIndexOf('/');
      if (idx < 0) return '.';
      if (idx === 0) return '/';
      return n.slice(0, idx);
    },
    resolve: function () {
      var resolved = '';
      for (var i = arguments.length - 1; i >= 0; i--) {
        var part = arguments[i];
        if (!part) continue;
        resolved = resolved ? part + '/' + resolved : part;
        if (part.charAt(0) === '/') break;
      }
      return normalizePosix(resolved || '/');
    },
  };

  var vfsShim = {
    existsSync: function (p) {
      return Object.prototype.hasOwnProperty.call(VFS, normalizePosix(p));
    },
    statSync: function (p) {
      var norm = normalizePosix(p);
      if (!Object.prototype.hasOwnProperty.call(VFS, norm)) {
        throw new Error('ENOENT: ' + norm);
      }
      return {
        isFile: function () {
          return true;
        },
      };
    },
    readFileSync: function (p) {
      var norm = normalizePosix(p);
      if (!Object.prototype.hasOwnProperty.call(VFS, norm)) {
        throw new Error('ENOENT: ' + norm);
      }
      return VFS[norm];
    },
  };

  var hasNativeNode = typeof require === 'function' && typeof process === 'object' && Boolean(process);
  var runtimePath = hasNativeNode ? require('path') : posixPath;
  var runtimeFs = hasNativeNode
    ? require('fs')
    : vfsShim;

  var extModule = { exports: {} };
  var localRequire = hasNativeNode
    ? require
    : function (modName) {
        if (modName === 'fs') return vfsShim;
        if (modName === 'path') return posixPath;
        throw new Error('Unexpected module require: ' + modName);
      };
  var localProcess = hasNativeNode
    ? process
    : {
        platform: 'darwin',
        exit: function (c) {
          if (typeof quit === 'function') quit(c);
        },
      };

  (function (module, exports, require, process) {
    __EXTENSION_SOURCE__
  })(extModule, extModule.exports, localRequire, localProcess);

  var ext = extModule.exports;

  function createMockVscode() {
    function Position(line, character) {
      this.line = line;
      this.character = character;
    }
    function Range(start, end) {
      this.start = start;
      this.end = end;
    }
    function Uri(scheme, fsPath, fragment) {
      this.scheme = scheme;
      this.fsPath = fsPath;
      this.fragment = fragment || '';
    }
    Uri.file = function (p) {
      return new Uri('file', runtimePath.resolve(p), '');
    };
    Uri.parse = function (raw) {
      return new Uri(raw.split(':')[0], raw, '');
    };
    Uri.prototype.with = function (change) {
      return new Uri(
        change.scheme !== undefined ? change.scheme : this.scheme,
        change.fsPath !== undefined ? change.fsPath : this.fsPath,
        change.fragment !== undefined ? change.fragment : this.fragment
      );
    };
    function DocumentLink(range, target) {
      this.range = range;
      this.target = target;
      this.tooltip = undefined;
    }

    var registeredCommands = new Map();
    var linkProviders = [];
    var shownDocuments = [];
    var refreshCalls = 0;
    var configValues = {};

    return {
      Position: Position,
      Range: Range,
      Uri: Uri,
      DocumentLink: DocumentLink,
      TextEditorRevealType: { InCenterIfOutsideViewport: 2 },
      commands: {
        registerCommand: function (id, handler) {
          registeredCommands.set(id, handler);
          return { dispose: function () {} };
        },
        executeCommand: function (id) {
          if (id === 'markdown.preview.refresh') {
            refreshCalls += 1;
            return Promise.resolve();
          }
          var args = Array.prototype.slice.call(arguments, 1);
          var fn = registeredCommands.get(id);
          assert(fn, 'Command not registered: ' + id);
          return fn.apply(null, args);
        },
      },
      languages: {
        registerDocumentLinkProvider: function (selector, provider) {
          linkProviders.push({ selector: selector, provider: provider });
          return { dispose: function () {} };
        },
      },
      workspace: {
        workspaceFolders: [{ uri: Uri.file(WS_DIR) }],
        getConfiguration: function (section) {
          return {
            get: function (key, defaultValue) {
              var fullKey = section ? section + '.' + key : key;
              if (Object.prototype.hasOwnProperty.call(configValues, fullKey)) {
                return configValues[fullKey];
              }
              return defaultValue;
            },
          };
        },
        openTextDocument: async function (uri) {
          var text = runtimeFs.readFileSync(uri.fsPath, 'utf8');
          var lines = text.split(/\r?\n/);
          return {
            uri: uri,
            lineCount: lines.length,
            getText: function () {
              return text;
            },
          };
        },
      },
      window: {
        activeTextEditor: null,
        showTextDocument: async function (doc, options) {
          var revealed = null;
          var editor = {
            document: doc,
            selection: options.selection,
            revealRange: function (r) {
              revealed = r;
            },
          };
          shownDocuments.push({ doc: doc, options: options, getRevealed: function () { return revealed; } });
          return editor;
        },
      },
      _state: {
        registeredCommands: registeredCommands,
        linkProviders: linkProviders,
        shownDocuments: shownDocuments,
        configValues: configValues,
        getRefreshCalls: function () {
          return refreshCalls;
        },
      },
    };
  }

  var dartFile = runtimePath.resolve(WS_DIR, 'src/foo.dart');
  var overviewFile = runtimePath.resolve(WS_DIR, 'docs/overview.md');
  var detailFile = runtimePath.resolve(WS_DIR, 'docs/detail.md');
  var pumlFile = runtimePath.resolve(WS_DIR, 'docs/standalone.puml');

  (async function runTests() {
    var vscode = createMockVscode();
    var context = { subscriptions: [] };
    ext.activate(context, vscode);

    assertEq(vscode._state.linkProviders.length, 1, 'One DocumentLinkProvider registered');
    var selector = vscode._state.linkProviders[0].selector;
    var provider = vscode._state.linkProviders[0].provider;
    assertEq(JSON.stringify(selector), JSON.stringify([{ language: 'markdown' }, { language: 'plantuml' }]), 'Selector matches markdown + plantuml');

    // 1. Markdown buffer: [[...]], ' @child:, inline prose @startuml skipped, external https:// untouched
    var mdDoc = {
      languageId: 'markdown',
      uri: vscode.Uri.file(overviewFile),
      getText: function () {
        return runtimeFs.readFileSync(overviewFile, 'utf8');
      },
    };
    var mdLinks = provider.provideDocumentLinks(mdDoc);
    assertEq(mdLinks.length, 5, 'Expected 5 internal links in overview.md');

    var resolvedMd = mdLinks.map(function (l) {
      return provider.resolveDocumentLink(l);
    });
    var byTarget = new Map(
      resolvedMd.map(function (l) {
        return [l._bmadTarget, l];
      })
    );

    assertEq(byTarget.get('detail.md#api-seq').target.fsPath, detailFile, 'detail.md#api-seq file');
    assertEq(byTarget.get('detail.md#api-seq').target.fragment, 'L9', 'detail.md#api-seq @startuml line');

    assertEq(byTarget.get('../src/foo.dart#L10').target.fsPath, dartFile, '../src/foo.dart#L10 file');
    assertEq(byTarget.get('../src/foo.dart#L10').target.fragment, 'L10', '../src/foo.dart#L10 line');
    assertEq(byTarget.get('../src/foo.dart#L10').tooltip, 'Dart impl', 'Tooltip extracted from {Dart impl}');

    assertEq(byTarget.get('detail.md#summary-table').target.fsPath, detailFile, 'Heading slug file');
    assertEq(byTarget.get('detail.md#summary-table').target.fragment, 'L3', 'Heading slug 1-based line');

    assertEq(byTarget.get('detail.md#custom-meta-id').target.fsPath, detailFile, '@id: target file');
    assertEq(byTarget.get('detail.md#custom-meta-id').target.fragment, 'L18', '@id: diagram 1-based line');

    // 2. PlantUML buffer: ' @parent:, ' @child:, and [[...]]
    var pumlDoc = {
      languageId: 'plantuml',
      uri: vscode.Uri.file(pumlFile),
      getText: function () {
        return runtimeFs.readFileSync(pumlFile, 'utf8');
      },
    };
    var pumlLinks = provider.provideDocumentLinks(pumlDoc).map(function (l) {
      return provider.resolveDocumentLink(l);
    });
    assertEq(pumlLinks.length, 3, 'Expected 3 links in standalone.puml');
    assertEq(pumlLinks[0].target.fsPath, overviewFile, '@parent target file');
    assertEq(pumlLinks[0].target.fragment, 'L6', '@parent skips inline prose @startuml on L3 and resolves L6');
    assertEq(pumlLinks[1].target.fsPath, detailFile, '@child target file');
    assertEq(pumlLinks[1].target.fragment, 'L18', '@child @id: 1-based line');
    assertEq(pumlLinks[2].target.fsPath, dartFile, 'puml [[...]] file');
    assertEq(pumlLinks[2].target.fragment, 'L10', 'puml [[...]] #L10');

    // 3. bmadDiag.openTarget command resolution (#L<line>, @startuml/@id:, heading slug, external ignored)
    var r1 = await vscode.commands.executeCommand('bmadDiag.openTarget', {
      target: '../src/foo.dart#L10',
      sourceUri: overviewFile,
    });
    assertEq(r1.filePath, dartFile, 'openTarget #L10 filePath');
    assertEq(r1.line, 10, 'openTarget #L10 1-based line');
    assertEq(vscode._state.shownDocuments[vscode._state.shownDocuments.length - 1].options.selection.start.line, 9, 'Editor 0-based selection line 9');

    var r2 = await vscode.commands.executeCommand('bmadDiag.openTarget', 'detail.md#api-seq', overviewFile);
    assertEq(r2.filePath, detailFile, 'openTarget @startuml filePath');
    assertEq(r2.line, 9, 'openTarget @startuml 1-based line');
    assertEq(vscode._state.shownDocuments[vscode._state.shownDocuments.length - 1].options.selection.start.line, 8, 'Editor 0-based selection line 8');

    var r3 = await vscode.commands.executeCommand('bmadDiag.openTarget', 'detail.md#summary-table', overviewFile);
    assertEq(r3.filePath, detailFile, 'openTarget heading slug filePath');
    assertEq(r3.line, 3, 'openTarget heading slug 1-based line');
    assertEq(vscode._state.shownDocuments[vscode._state.shownDocuments.length - 1].options.selection.start.line, 2, 'Editor 0-based selection line 2');

    var rExt = await vscode.commands.executeCommand('bmadDiag.openTarget', 'https://example.com', overviewFile);
    assertEq(rExt, null, 'External URL never intercepted by bmadDiag.openTarget');

    // 4. Edge cases: [[target{tooltip}Label]], `<svg><a>` slug, #l1/#L1 priority, untitled + workspaceFolders[0] fallback, CDN & unknown scheme source extraction
    var untitledDoc = {
      languageId: 'markdown',
      uri: new vscode.Uri('untitled', 'Untitled-1', ''),
      getText: function () {
        return [
          'Inline triple ```code``` does not open a fence.',
          '[[docs/detail.md#the-svga-bridge{NoSpaceTip}BridgeLabel]]',
          '[[docs/detail.md#l1{Lowercase l1 heading}L1Head]]',
          '[[docs/detail.md#L2{Diagram named L2}L2Diag]]',
        ].join('\n');
      },
    };
    var untitledLinks = provider.provideDocumentLinks(untitledDoc).map(function (l) {
      return provider.resolveDocumentLink(l);
    });
    assertEq(untitledLinks.length, 3, 'Untitled buffer resolves relative to workspaceFolders[0] keeping leaf dir');
    assertEq(untitledLinks[0].tooltip, 'NoSpaceTip', 'No-space tooltip parsed');
    assertEq(untitledLinks[0].target.fsPath, detailFile, 'Workspace folder leaf preserved');
    assertEq(untitledLinks[0].target.fragment, 'L25', '`<svg><a>` heading slug resolved to L25');
    assertEq(untitledLinks[1].target.fragment, 'L27', '#l1 resolved to ## L1 heading on L27 instead of line 1');
    assertEq(untitledLinks[2].target.fragment, 'L30', '#L2 resolved to @startuml L2 on L30 before line fallback');

    // openTarget fallback to workspaceFolders[0] when activeTextEditor is untitled
    vscode.window.activeTextEditor = { document: untitledDoc };
    var rWs = await vscode.commands.executeCommand('bmadDiag.openTarget', 'docs/detail.md#the-svga-bridge');
    assertEq(rWs.filePath, detailFile, 'openTarget fell back to workspaceFolders[0]');
    assertEq(rWs.line, 25, 'openTarget resolved `<svg><a>` heading line');

    // Reject unknown URI schemes in extractSourceBase while accepting CDN URIs
    assertEq(ext.extractSourceBase('untitled:Untitled-1'), null, 'untitled: URI string rejected');
    assertEq(ext.extractSourceBase('git:/repo/file.md'), null, 'git: URI string rejected');
    var cdnSource = ext.extractSourceBase('https://file+.vscode-resource.vscode-cdn.net' + overviewFile);
    assert(cdnSource && cdnSource.filePath === overviewFile, 'CDN source URI extracted');

    // 5. PlantUML SVG link sanitization (workspace links stripped, external links untouched, nested <svg> preserved)
    var rawSvg =
      '<?xml version="1.0" encoding="UTF-8" standalone="no"?>' +
      '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">' +
      '<a href="../../../foo.yaml" target="_top" xlink:show="new"><text>Local</text></a>' +
      '<svg width="16" height="16"><text>NestedSprite</text></svg>' +
      '<a xlink:href="detail.md#api-seq" target="_blank" xlink:show="new"><text>XLinkLocal</text></a>' +
      '<a href="https://example.com" target="_top" xlink:show="new"><text>External</text></a>' +
      '<a href="mailto:test@example.com" target="_top" xlink:show="new"><text>Mail</text></a>' +
      '</svg><!-- trailing -->';
    var sanitizedSvg = ext.sanitizePlantUmlSvg(rawSvg);
    assert(sanitizedSvg.indexOf('<?xml') < 0, 'XML prologue stripped from inline SVG');
    assert(sanitizedSvg.indexOf('<!-- trailing -->') < 0, 'Trailing content after outer </svg> stripped');
    assert(sanitizedSvg.indexOf('<svg width="16" height="16"><text>NestedSprite</text></svg>') >= 0, 'Nested <svg> preserved without premature truncation');
    assert(sanitizedSvg.indexOf('<a href="../../../foo.yaml"><text>Local</text></a>') >= 0, 'Workspace href target/xlink:show stripped');
    assert(sanitizedSvg.indexOf('<a xlink:href="detail.md#api-seq"><text>XLinkLocal</text></a>') >= 0, 'Workspace xlink:href target/xlink:show stripped');
    assert(sanitizedSvg.indexOf('<a href="https://example.com" target="_top" xlink:show="new">') >= 0, 'External https link untouched');
    assert(sanitizedSvg.indexOf('<a href="mailto:test@example.com" target="_top" xlink:show="new">') >= 0, 'External mailto link untouched');

    // Helper: minimal markdown-it mock supporting core.ruler and renderer.rules
    function createMockMd() {
      var coreRules = [];
      var md = {
        core: {
          ruler: {
            push: function (name, fn) {
              coreRules.push({ name: name, fn: fn });
            },
          },
        },
        renderer: {
          rules: {
            fence: function (tokens, idx) {
              return '<pre><code>' + tokens[idx].info + ':' + tokens[idx].content + '</code></pre>';
            },
          },
        },
        renderTokens: function (tokens) {
          var state = { tokens: tokens };
          for (var i = 0; i < coreRules.length; i++) {
            coreRules[i].fn(state);
          }
          var outHtml = '';
          for (var j = 0; j < tokens.length; j++) {
            var tok = tokens[j];
            var rule = md.renderer.rules[tok.type];
            assert(typeof rule === 'function', 'Missing renderer rule for token type: ' + tok.type);
            outHtml += rule(tokens, j, {}, {}, md.renderer);
          }
          return outHtml;
        },
      };
      return md;
    }

    function applyJebbsPlugin(md) {
      md.core.ruler.push('plantumlWorker', function (state) {
        for (var i = 0; i < state.tokens.length; i++) {
          var t = state.tokens[i];
          if (t.type === 'fence' && /^(plantuml|puml|uml)\b/i.test((t.info || '').trim())) {
            t.type = 'plantuml';
          }
        }
      });
      md.renderer.rules.plantuml = function () {
        return '<img src="http://jebbs-remote-server/svg/123" />';
      };
      return md;
    }

    // 6. Cold render, in-flight deduplication, warm cache hit, custom command, and error handling
    var pendingRenders = [];
    var renderCalls = [];
    var pumlVscode = createMockVscode();
    var activated = ext.activate({ subscriptions: [] }, pumlVscode, {
      maxCacheSize: 2,
      renderPlantUml: function (source, command, timeoutMs, cb) {
        renderCalls.push({ source: source, command: command, timeoutMs: timeoutMs });
        pendingRenders.push({ source: source, command: command, cb: cb });
      },
    });
    assert(typeof activated.extendMarkdownIt === 'function', 'activate() returns extendMarkdownIt');

    // Load order A: jebbs loads BEFORE bmad
    var mdAfterJebbs = createMockMd();
    applyJebbsPlugin(mdAfterJebbs);
    activated.extendMarkdownIt(mdAfterJebbs);

    var diagramSrc = '@startuml\nA -> B\n@enduml';
    var coldHtml1 = mdAfterJebbs.renderTokens([
      { type: 'fence', info: 'plantuml', content: diagramSrc },
      { type: 'fence', info: 'javascript', content: 'console.log(1);' },
    ]);
    assert(coldHtml1.indexOf('bmad-plantuml-loading') >= 0, 'Cold render returns loading placeholder');
    assert(coldHtml1.indexOf('jebbs-remote-server') < 0, 'jebbs <img> overridden when bmad loads after jebbs');
    assert(coldHtml1.indexOf('<pre><code>javascript:console.log(1);</code></pre>') >= 0, 'Non-PlantUML fence delegates to prior rule');
    assertEq(renderCalls.length, 1, 'Cold render spawns CLI once');
    assertEq(renderCalls[0].command, 'plantuml', 'Default command is plantuml');

    // Second render while in-flight must deduplicate
    var coldHtml2 = mdAfterJebbs.renderTokens([{ type: 'fence', info: 'puml', content: diagramSrc }]);
    assert(coldHtml2.indexOf('bmad-plantuml-loading') >= 0, 'In-flight render returns loading placeholder');
    assertEq(renderCalls.length, 1, 'In-flight render deduplicated per content hash');

    // Flush async render callback
    pendingRenders.shift().cb(null, rawSvg);
    assertEq(pumlVscode._state.getRefreshCalls(), 1, 'markdown.preview.refresh triggered on completion');

    // Warm render returns cached inline SVG synchronously without spawning CLI
    var warmHtml = mdAfterJebbs.renderTokens([{ type: 'fence', info: 'uml', content: diagramSrc }]);
    assert(warmHtml.indexOf('<svg ') >= 0, 'Warm render returns cached inline <svg>');
    assert(warmHtml.indexOf('<a href="../../../foo.yaml"><text>Local</text></a>') >= 0, 'Cached SVG has sanitized workspace links');
    assert(warmHtml.indexOf('target="_top" xlink:show="new"><text>External</text>') >= 0, 'Cached SVG preserves external link attributes');
    assertEq(renderCalls.length, 1, 'Warm render does not spawn CLI again');

    // Load order B: bmad loads BEFORE jebbs
    var mdBeforeJebbs = createMockMd();
    activated.extendMarkdownIt(mdBeforeJebbs);
    applyJebbsPlugin(mdBeforeJebbs);
    var beforeJebbsHtml = mdBeforeJebbs.renderTokens([{ type: 'fence', info: 'plantuml', content: diagramSrc }]);
    assert(beforeJebbsHtml.indexOf('<svg ') >= 0, 'bmad inline SVG wins when bmad loads before jebbs');
    assert(beforeJebbsHtml.indexOf('jebbs-remote-server') < 0, 'jebbs <img> never emitted when bmad loads before jebbs');

    // Custom bmadDiag.plantumlCommand setting + empty whitespace fallback
    pumlVscode._state.configValues['bmadDiag.plantumlCommand'] = '  /custom/bin/plantuml  ';
    mdAfterJebbs.renderTokens([{ type: 'fence', info: 'plantuml', content: 'A -> C' }]);
    assertEq(renderCalls.length, 2, 'Custom command triggers new render');
    assertEq(renderCalls[1].command, '/custom/bin/plantuml', 'Configured plantumlCommand trimmed and used');
    assert(renderCalls[1].source.indexOf('@startuml\nA -> C\n@enduml') === 0, 'Bare diagram wrapped in @startuml/@enduml');

    // Error handling: non-zero exit / missing binary caches readable inline <pre>
    pendingRenders.shift().cb(new Error('spawn /custom/bin/plantuml ENOENT'));
    assertEq(pumlVscode._state.getRefreshCalls(), 2, 'Refresh triggered on render error');
    var errHtml = mdAfterJebbs.renderTokens([{ type: 'fence', info: 'plantuml', content: 'A -> C' }]);
    assert(errHtml.indexOf('<pre class="bmad-plantuml-error">') >= 0, 'Error renders inline <pre>');
    assert(errHtml.indexOf('ENOENT') >= 0, 'Error message surfaced in inline <pre>');

    // Whitespace-only setting falls back to default 'plantuml'
    pumlVscode._state.configValues['bmadDiag.plantumlCommand'] = '   ';
    assertEq(ext.getPlantUmlCommand(pumlVscode), 'plantuml', 'Whitespace plantumlCommand falls back to plantuml');

    // LRU eviction (maxCacheSize = 2): inserting 3rd entry evicts oldest (diagramSrc)
    mdAfterJebbs.renderTokens([{ type: 'fence', info: 'plantuml', content: 'X -> Y' }]);
    pendingRenders.shift().cb(null, '<svg><text>XY</text></svg>');
    assertEq(renderCalls.length, 3, 'Third distinct diagram rendered');
    mdAfterJebbs.renderTokens([{ type: 'fence', info: 'plantuml', content: diagramSrc }]);
    assertEq(renderCalls.length, 4, 'Evicted oldest diagram re-renders on subsequent access');
    pendingRenders.shift().cb(null, rawSvg);

    // 7. Under native Node, verify defaultRenderPlantUml handles missing binary & non-zero exit cleanly
    if (hasNativeNode) {
      await new Promise(function (resolve, reject) {
        ext.defaultRenderPlantUml('@startuml\nA->B\n@enduml\n', 'bmad-nonexistent-plantuml-binary-xyz', 2000, function (err) {
          try {
            assert(err, 'Missing binary produces error');
            resolve();
          } catch (e) {
            reject(e);
          }
        });
      });
      await new Promise(function (resolve, reject) {
        ext.defaultRenderPlantUml('@startuml\nA->B\n@enduml\n', 'false', 2000, function (err) {
          try {
            assert(err && /exited with code/i.test(err.message), 'Non-zero exit produces readable error');
            resolve();
          } catch (e) {
            reject(e);
          }
        });
      });
      var hangScript = runtimePath.resolve(WS_DIR, 'hang-plantuml.sh');
      runtimeFs.writeFileSync(hangScript, '#!/bin/sh\nsleep 5\n', 'utf8');
      runtimeFs.chmodSync(hangScript, 0o755);
      try {
        await new Promise(function (resolve, reject) {
          ext.defaultRenderPlantUml('@startuml\nA->B\n@enduml\n', hangScript, 100, function (err) {
            try {
              assert(err && /timed out/i.test(err.message), 'Timeout kills child and produces timeout error');
              resolve();
            } catch (e) {
              reject(e);
            }
          });
        });
      } finally {
        try {
          runtimeFs.unlinkSync(hangScript);
        } catch (_) {}
      }
    }

    out('EXTENSION_TESTS_OK');
  })().catch(fail);
})();
"""


class InstallIdeExtensionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_install_replaces_old_version_and_upserts_extensions_json(self) -> None:
        ext_root = self.tmp_path / "extensions"
        stale_dir = ext_root / "bmad.diag-plantuml-links-0.0.1"
        stale_dir.mkdir(parents=True)
        (stale_dir / "obsolete.txt").write_text("old", encoding="utf-8")

        existing_other = {
            "identifier": {"id": "jebbs.plantuml"},
            "version": "2.18.1",
            "location": {"$mid": 1, "fsPath": "/ext/jebbs.plantuml-2.18.1", "scheme": "file"},
            "relativeLocation": "jebbs.plantuml-2.18.1",
        }
        stale_entry = {
            "identifier": {"id": "bmad.diag-plantuml-links"},
            "version": "0.0.1",
            "location": {"$mid": 1, "fsPath": str(stale_dir), "scheme": "file"},
            "relativeLocation": "bmad.diag-plantuml-links-0.0.1",
        }
        index_path = ext_root / "extensions.json"
        index_path.write_text(json.dumps([existing_other, stale_entry], indent=2), encoding="utf-8")

        proc = subprocess.run(
            [sys.executable, str(INSTALL_SCRIPT), "--target-dir", str(ext_root)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["version"], "0.2.0")

        self.assertFalse(stale_dir.exists(), "Old -0.0.1 folder must be removed")
        installed_dir = ext_root / "bmad.diag-plantuml-links-0.2.0"
        self.assertTrue((installed_dir / "package.json").is_file())
        self.assertTrue((installed_dir / "extension.js").is_file())
        self.assertTrue((installed_dir / "preview-svg-links.js").is_file())

        leftovers = [p.name for p in ext_root.iterdir() if p.name.endswith(".tmp")]
        self.assertEqual(leftovers, [])

        entries = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0], existing_other)

        bmad_entry = entries[1]
        self.assertEqual(bmad_entry["identifier"], {"id": "bmad.diag-plantuml-links"})
        self.assertEqual(bmad_entry["version"], "0.2.0")
        self.assertEqual(bmad_entry["relativeLocation"], "bmad.diag-plantuml-links-0.2.0")
        self.assertEqual(bmad_entry["location"]["fsPath"], os.path.abspath(installed_dir))
        self.assertEqual(bmad_entry["location"]["scheme"], "file")
        self.assertTrue(bmad_entry["location"]["external"].startswith("file://"))

    def test_install_creates_missing_dir_and_skips_missing_index(self) -> None:
        missing_target = self.tmp_path / "deep" / "custom-extensions"
        self.assertFalse(missing_target.exists())

        proc = subprocess.run(
            [sys.executable, str(INSTALL_SCRIPT), "--target-dir", str(missing_target)],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["installed"]), 1)
        self.assertFalse(payload["installed"][0]["index_updated"])
        self.assertTrue((missing_target / "bmad.diag-plantuml-links-0.2.0" / "package.json").is_file())
        self.assertFalse((missing_target / "extensions.json").exists())

    def test_install_rejects_overlapping_source_and_target_preserving_existing(self) -> None:
        ext_root = self.tmp_path / "extensions"
        installed_dir = ext_root / "bmad.diag-plantuml-links-0.2.0"
        shutil.copytree(EXT_DIR, installed_dir)
        marker = installed_dir / "keep.txt"
        marker.write_text("preserve-me", encoding="utf-8")

        proc = subprocess.run(
            [
                sys.executable,
                str(INSTALL_SCRIPT),
                "--source-dir",
                str(installed_dir),
                "--target-dir",
                str(ext_root),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 1)
        payload = json.loads(proc.stdout)
        self.assertFalse(payload["ok"])
        self.assertTrue(marker.is_file(), "Existing extension dir must not be deleted when source overlaps target")

    def test_auto_discovery_installs_into_existing_ide_homes(self) -> None:
        fake_home = self.tmp_path / "home"
        vscode_ext = fake_home / ".vscode" / "extensions"
        vscode_ext.mkdir(parents=True)
        (vscode_ext / "extensions.json").write_text("[]", encoding="utf-8")
        (fake_home / ".antigravity-ide").mkdir(parents=True)

        code = install_ide_extension.main(["--home", str(fake_home)])
        self.assertEqual(code, 0)
        self.assertTrue((vscode_ext / "bmad.diag-plantuml-links-0.2.0" / "extension.js").is_file())
        self.assertTrue(
            (fake_home / ".antigravity-ide" / "extensions" / "bmad.diag-plantuml-links-0.2.0" / "extension.js").is_file()
        )
        self.assertFalse((fake_home / ".cursor").exists())

        vscode_index = json.loads((vscode_ext / "extensions.json").read_text(encoding="utf-8"))
        self.assertEqual(len(vscode_index), 1)
        self.assertEqual(vscode_index[0]["identifier"]["id"], "bmad.diag-plantuml-links")

    def test_manifest_and_customization_expose_ide_menu(self) -> None:
        pkg = json.loads(PACKAGE_JSON.read_text(encoding="utf-8"))
        self.assertEqual(pkg["publisher"], "bmad")
        self.assertEqual(pkg["name"], "diag-plantuml-links")
        self.assertEqual(pkg["version"], "0.2.0")
        self.assertNotIn("dependencies", pkg)
        self.assertNotIn("devDependencies", pkg)
        self.assertIn("onLanguage:markdown", pkg["activationEvents"])
        self.assertIn("onLanguage:plantuml", pkg["activationEvents"])
        self.assertTrue(pkg["contributes"].get("markdown.markdownItPlugins"))
        self.assertIn("./preview-svg-links.js", pkg["contributes"]["markdown.previewScripts"])
        cfg_props = pkg["contributes"].get("configuration", {}).get("properties", {})
        self.assertEqual(cfg_props.get("bmadDiag.plantumlCommand", {}).get("default"), "plantuml")
        commands = {c["command"] for c in pkg["contributes"]["commands"]}
        self.assertIn("bmadDiag.openTarget", commands)

        resolver = PROJECT_ROOT / "_bmad" / "scripts" / "resolve_customization.py"
        proc = subprocess.run(
            [
                "uv",
                "run",
                str(resolver),
                "--skill",
                str(SKILL_ROOT),
                "--project-root",
                str(PROJECT_ROOT),
                "--key",
                "agent",
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(proc.returncode, 0, f"stderr: {proc.stderr}")
        resolved = json.loads(proc.stdout)
        menu_codes = [item["code"] for item in resolved["agent"]["menu"]]
        self.assertIn("IDE", menu_codes)

    def test_preview_svg_links_headless_js(self) -> None:
        combined_js = PREVIEW_JS.read_text(encoding="utf-8") + "\n" + PREVIEW_HARNESS_JS
        harness_file = self.tmp_path / "run_preview_tests.js"
        harness_file.write_text(combined_js, encoding="utf-8")

        engines = find_working_js_engines()
        self.assertTrue(engines, "Expected at least one working headless JS engine (node or jsc)")
        for kind, engine in engines:
            proc = subprocess.run([engine, str(harness_file)], capture_output=True, text=True)
            self.assertEqual(
                proc.returncode,
                0,
                f"Preview JS tests failed under {kind} ({engine}):\nstdout={proc.stdout}\nstderr={proc.stderr}",
            )
            self.assertIn("PREVIEW_TESTS_OK", proc.stdout)

    def test_extension_links_and_open_target_headless_js(self) -> None:
        engines = find_working_js_engines()
        self.assertTrue(engines, "Expected at least one working headless JS engine (node or jsc)")

        ws_dir = Path(os.path.abspath(self.tmp_path / "ws"))
        docs_dir = ws_dir / "docs"
        src_dir = ws_dir / "src"
        docs_dir.mkdir(parents=True)
        src_dir.mkdir(parents=True)

        dart_file = src_dir / "foo.dart"
        dart_file.write_text("\n".join(f"// line {i}" for i in range(1, 16)) + "\n", encoding="utf-8")

        overview_file = docs_dir / "overview.md"
        overview_file.write_text(
            "# Enterprise Overview\n\n"
            "Inline prose mentions (`@startuml ctx ... @enduml`) before real block.\n\n"
            "```plantuml\n"
            "@startuml ctx\n"
            "' @type: component\n"
            "' @child: API -> detail.md#api-seq\n"
            'component "API [[detail.md#api-seq{Drill down} API]]" as API\n'
            'component "Impl [[../src/foo.dart#L10{Dart impl} Code]]" as Impl\n'
            'component "Summary [[detail.md#summary-table{Section} Table]]" as Summary\n'
            'component "MetaDiag [[detail.md#custom-meta-id{By meta id} Meta]]" as MetaDiag\n'
            'component "External [[https://example.com{External} Web]]" as Ext\n'
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )

        detail_file = docs_dir / "detail.md"
        detail_file.write_text(
            "# Detail Sheet\n\n"
            "## Summary Table\n\n"
            "| Col | Val |\n"
            "| --- | --- |\n\n"
            "```plantuml\n"
            "@startuml api-seq\n"
            "' @type: sequence\n"
            "' @parent: overview.md#ctx\n"
            "participant Client\n"
            "Client -> API: call\n"
            "@enduml\n"
            "```\n\n"
            "```plantuml\n"
            "@startuml raw-header\n"
            "' @id: custom-meta-id\n"
            "' @type: component\n"
            "[Worker]\n"
            "@enduml\n"
            "```\n\n"
            "## The `<svg><a>` Bridge\n\n"
            "## L1\n\n"
            "```plantuml\n"
            "@startuml L2\n"
            "' @type: component\n"
            "[Stage]\n"
            "@enduml\n"
            "```\n",
            encoding="utf-8",
        )

        puml_file = docs_dir / "standalone.puml"
        puml_file.write_text(
            "@startuml standalone\n"
            "' @parent: overview.md#ctx\n"
            "' @child: Worker -> detail.md#custom-meta-id\n"
            'component "Code [[../src/foo.dart#L10{Source} Foo]]" as C\n'
            "@enduml\n",
            encoding="utf-8",
        )

        vfs_map = {
            p.as_posix(): p.read_text(encoding="utf-8")
            for p in (dart_file, overview_file, detail_file, puml_file)
        }

        harness_code = (
            EXTENSION_PORTABLE_HARNESS_TEMPLATE.replace("__VFS_JSON__", json.dumps(vfs_map))
            .replace("__WS_DIR_JSON__", json.dumps(ws_dir.as_posix()))
            .replace("__EXTENSION_SOURCE__", EXTENSION_JS.read_text(encoding="utf-8"))
        )
        harness_file = self.tmp_path / "run_extension_tests.js"
        harness_file.write_text(harness_code, encoding="utf-8")

        for kind, engine in engines:
            proc = subprocess.run([engine, str(harness_file)], capture_output=True, text=True)
            self.assertEqual(
                proc.returncode,
                0,
                f"extension.js tests failed under {kind} ({engine}):\nstdout={proc.stdout}\nstderr={proc.stderr}",
            )
            self.assertIn("EXTENSION_TESTS_OK", proc.stdout)


if __name__ == "__main__":
    unittest.main()

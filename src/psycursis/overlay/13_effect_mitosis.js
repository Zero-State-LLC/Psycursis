  /* Psycursis Visual Engine — Stage 2 Effect: True Mitosis (2D Metaball SDF Liquid Bridge) */
  (() => {
    const MAX_BALLS = 25; // slot 0 = AI-01 prime, slots 1..24 = spawning/returning/nearby satellites
    const SPAWN_WINDOW_MS = 450;
    const MERGE_RADIUS_PX = 148;
    const BRIDGE_MAX_DIST = 300;

    let glRef = null;
    let prog = null;
    let vao = null;
    let bufQuad = null;

    let uRes = null;
    let uBbox = null;
    let uLight = null;
    let uTime = null;
    let uCount = null;
    let uPosRad = null;
    let uCol = null;

    // Preallocated uniform Float32Arrays (zero per-frame heap allocs)
    const ballPosRad = new Float32Array(MAX_BALLS * 4); // x, y, radius, bridgeWeight
    const ballColor = new Float32Array(MAX_BALLS * 4);  // r, g, b, alpha
    let ballCount = 0;
    let bboxMinX = 0;
    let bboxMinY = 0;
    let bboxMaxX = 0;
    let bboxMaxY = 0;
    let simTime = 0;

    const VS = `#version 300 es
    layout(location = 0) in vec2 a_corner;
    uniform vec2 u_res;
    uniform vec4 u_bbox; // minX, minY, maxX, maxY
    out vec2 v_pos;
    void main() {
      vec2 t = a_corner * 0.5 + 0.5;
      vec2 pos = mix(u_bbox.xy, u_bbox.zw, t);
      vec2 ndc = (pos / u_res) * 2.0 - 1.0;
      gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
      v_pos = pos;
    }`;

    const FS = `#version 300 es
    precision highp float;
    in vec2 v_pos;
    uniform float u_light;
    uniform float u_time;
    uniform int u_count;
    uniform vec4 u_posRad[${MAX_BALLS}]; // x, y, radius, bridgeWeight
    uniform vec4 u_col[${MAX_BALLS}];    // r, g, b, alpha
    out vec4 outColor;

    // Polynomial smooth minimum returning (distance, blendFactor)
    vec2 smin(float a, float b, float k) {
      float h = clamp(0.5 + 0.5 * (b - a) / max(k, 0.001), 0.0, 1.0);
      float d = mix(b, a, h) - k * h * (1.0 - h);
      return vec2(d, 1.0 - h);
    }

    // Distance to a tapered capsule neck between a (prime) and b (satellite)
    float sdTaperedBridge(vec2 p, vec2 a, vec2 b, float r0, float r1, float pinch) {
      vec2 pa = p - a;
      vec2 ba = b - a;
      float h = clamp(dot(pa, ba) / max(dot(ba, ba), 0.001), 0.0, 1.0);
      float neckDip = 1.0 - pinch * sin(h * 3.14159265);
      float r = mix(r0, r1, h) * max(0.08, neckDip);
      return length(pa - ba * h) - r;
    }

    // Returns vec4(sdfDist, r, g, b)
    vec4 evalField(vec2 p) {
      vec4 prime = u_posRad[0];
      float d = length(p - prime.xy) - prime.z;
      vec3 col = u_col[0].rgb;

      for (int i = 1; i < ${MAX_BALLS}; i++) {
        if (i >= u_count) break;
        vec4 s = u_posRad[i];
        float bw = s.w;
        float distPair = length(s.xy - prime.xy);
        float dSat = length(p - s.xy) - s.z;

        // Smooth-min radius swells when close or during mitosis necking
        float k = mix(22.0, 44.0, clamp(bw, 0.0, 1.0));
        vec2 mSat = smin(d, dSat, k);
        d = mSat.x;
        col = mix(col, u_col[i].rgb, mSat.y * 0.92);

        // Liquid-metal stretching filament that necks down and pinches off cleanly
        if (bw > 0.03 && distPair > 4.0 && distPair < ${BRIDGE_MAX_DIST.toFixed(1)}) {
          float stretchFrac = clamp(distPair / ${BRIDGE_MAX_DIST.toFixed(1)}, 0.0, 1.0);
          float pinch = clamp(0.45 + stretchFrac * 0.42 + (1.0 - bw) * 0.35, 0.25, 0.92);
          float rPrimeNeck = prime.z * (0.48 * bw);
          float rSatNeck = s.z * (0.42 * bw);
          float dBridge = sdTaperedBridge(p, prime.xy, s.xy, rPrimeNeck, rSatNeck, pinch);
          float bk = mix(10.0, 26.0, bw);
          vec2 mBr = smin(d, dBridge, bk);
          vec2 pa = p - prime.xy;
          vec2 ba = s.xy - prime.xy;
          float tAlong = clamp(dot(pa, ba) / max(dot(ba, ba), 0.001), 0.0, 1.0);
          vec3 brCol = mix(u_col[0].rgb, u_col[i].rgb, tAlong);
          d = mBr.x;
          col = mix(col, brCol, mBr.y * 0.85);
        }
      }
      return vec4(d, col);
    }

    void main() {
      vec4 f = evalField(v_pos);
      float d = f.x;
      if (d > 26.0) discard;

      vec3 baseCol = f.yzw;
      float inside = smoothstep(0.9, -0.9, d);

      // Cheap 2-tap SDF gradient normal for liquid specular shading
      float e = 1.6;
      float dx = evalField(v_pos + vec2(e, 0.0)).x - d;
      float dy = evalField(v_pos + vec2(0.0, e)).x - d;
      vec2 grad = vec2(dx, dy);
      float gLen = length(grad) + 1e-4;
      vec2 n2 = grad / gLen;
      float dome = clamp(-d / 16.0, 0.0, 1.0);
      vec3 nrm = normalize(vec3(n2 * (1.0 - dome * 0.55), mix(0.28, 0.96, dome)));

      // Key & rim lighting for liquid metal meniscus
      vec3 lightDir = normalize(vec3(-0.48 + sin(u_time * 1.1) * 0.18, -0.62, 0.72));
      vec3 viewDir = vec3(0.0, 0.0, 1.0);
      vec3 halfDir = normalize(lightDir + viewDir);
      float diff = clamp(dot(nrm, lightDir) * 0.5 + 0.5, 0.0, 1.0);
      float spec = pow(max(dot(nrm, halfDir), 0.0), 28.0);
      float fresnel = pow(1.0 - max(dot(nrm, viewDir), 0.0), 2.4);

      if (u_light < 0.5) {
        // Dark mode: glowing specular liquid-plasma bridge
        float halo = exp(-max(d, 0.0) * 0.145) * 0.48;
        vec3 core = baseCol * (0.48 + 0.78 * diff) + mix(baseCol, vec3(1.0), 0.75) * (spec * 0.92 + fresnel * 0.52);
        vec3 col = core * inside + baseCol * halo * (1.0 - inside * 0.35);
        float a = clamp(inside * 0.86 + halo * 0.85, 0.0, 0.92);
        if (a < 0.004) discard;
        outColor = vec4(col * a, a);
      } else {
        // Light mode: translucent tinted watercolor liquid-ink bridge (keeps card text readable)
        float shadow = exp(-max(d, 0.0) * 0.22) * 0.14;
        vec3 inkBase = mix(baseCol * 1.12, vec3(0.18, 0.24, 0.36), 0.14);
        float edgeRim = smoothstep(-5.5, 0.5, d) * inside;
        vec3 metal = mix(inkBase * (0.85 + 0.22 * diff), baseCol * 0.72, edgeRim * 0.55);
        metal += vec3(0.98, 0.99, 1.0) * (spec * 0.58);
        metal += baseCol * (fresnel * 0.22);
        vec3 col = mix(baseCol * 0.65, metal, inside);
        float a = clamp(inside * 0.54 + shadow * (1.0 - inside), 0.0, 0.60);
        if (a < 0.004) discard;
        outColor = vec4(col * a, a);
      }
    }`;

    function releaseResources(gl) {
      if (!gl) return;
      if (prog) { gl.deleteProgram(prog); prog = null; }
      if (bufQuad) { gl.deleteBuffer(bufQuad); bufQuad = null; }
      if (vao) { gl.deleteVertexArray(vao); vao = null; }
    }

    const mitosisEffect = {
      id: 'mitosis',
      costTier: 1,

      init(ctx) {
        const gl = ctx.gl;
        if (!gl) return false;
        glRef = gl;

        prog = ctx.linkProgram(VS, FS);
        if (!prog) {
          releaseResources(gl);
          return false;
        }

        vao = gl.createVertexArray();
        bufQuad = gl.createBuffer();
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, bufQuad);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 0, 0);
        gl.vertexAttribDivisor(0, 0);
        gl.bindVertexArray(null);

        uRes = gl.getUniformLocation(prog, 'u_res');
        uBbox = gl.getUniformLocation(prog, 'u_bbox');
        uLight = gl.getUniformLocation(prog, 'u_light');
        uTime = gl.getUniformLocation(prog, 'u_time');
        uCount = gl.getUniformLocation(prog, 'u_count');
        uPosRad = gl.getUniformLocation(prog, 'u_posRad[0]');
        uCol = gl.getUniformLocation(prog, 'u_col[0]');
        ballCount = 0;
        return true;
      },

      update(dtMs, nowMs, state) {
        if (!glRef || !prog) {
          ballCount = 0;
          return false;
        }
        simTime = nowMs * 0.001;

        const prime = state.cursors.get(PRIME_PID);
        const px = (prime && prime.state === 'active') ? prime.rx : state.primeAnchor.x;
        const py = (prime && prime.state === 'active') ? prime.ry : state.primeAnchor.y;
        const pCol = (prime && prime.color) ? prime.color : '#E53935';
        const pScale = (prime && prime.state === 'active') ? Math.max(0.6, prime.scale) : 0.85;
        const pRad = 15.0 * pScale;

        let count = 1;
        let minX = px - pRad;
        let minY = py - pRad;
        let maxX = px + pRad;
        let maxY = py + pRad;
        let hasActiveLink = false;

        for (const c of state.cursors.values()) {
          if (c.isPrime || c.state === 'dormant' || c.opacity <= 0.02) continue;
          if (count >= MAX_BALLS) break;

          const spawnAge = nowMs - c.spawnedAt;
          const isSpawning = spawnAge >= 0 && spawnAge < SPAWN_WINDOW_MS;
          const isReturning = c.state === 'returning';
          const dist = Math.hypot(c.rx - px, c.ry - py);
          const isNearby = dist < MERGE_RADIUS_PX;
          const load = Math.max(0, Math.min(1, c.sigLoad || 0));
          const isLoaded = load > 0.05 && dist < BRIDGE_MAX_DIST;

          if (!isSpawning && !isReturning && !isNearby && !isLoaded) continue;

          // Compute liquid bridge weight for smooth stretch -> neck -> pinch-off
          let weight = 0;
          if (isSpawning) {
            const t = Math.max(0, Math.min(1, spawnAge / SPAWN_WINDOW_MS));
            // Smooth cubic falloff so neck stays plump early and pinches sharply near 450ms
            weight = (1 - t) * (1 - t * 0.45);
          }
          if (isReturning) {
            const nearW = 1.0 - Math.max(0, Math.min(1, dist / BRIDGE_MAX_DIST));
            const retW = 0.25 + nearW * 0.82;
            if (retW > weight) weight = retW;
          }
          if (isNearby) {
            const proxW = 1.0 - dist / MERGE_RADIUS_PX;
            const coh = proxW * proxW * 0.92;
            if (coh > weight) weight = coh;
          }
          if (isLoaded) {
            const loadW = load * 0.78 * (1 - dist / (BRIDGE_MAX_DIST * 1.15));
            if (loadW > weight) weight = loadW;
          }
          if (weight < 0.04) continue;

          const rad = Math.max(7.5, 13.5 * Math.max(0.35, c.scale) * (1 + load * 0.28));
          const off = count * 4;
          ballPosRad[off] = c.rx;
          ballPosRad[off + 1] = c.ry;
          ballPosRad[off + 2] = rad;
          ballPosRad[off + 3] = Math.min(1.0, weight);

          engineCtx.parseHexColor(c.color, ballColor, off);
          ballColor[off + 3] = Math.min(1.0, c.opacity);

          if (c.rx - rad < minX) minX = c.rx - rad;
          if (c.ry - rad < minY) minY = c.ry - rad;
          if (c.rx + rad > maxX) maxX = c.rx + rad;
          if (c.ry + rad > maxY) maxY = c.ry + rad;

          count++;
          hasActiveLink = true;
        }

        if (!hasActiveLink) {
          ballCount = 0;
          return false;
        }

        ballPosRad[0] = px;
        ballPosRad[1] = py;
        ballPosRad[2] = pRad;
        ballPosRad[3] = 1.0;
        engineCtx.parseHexColor(pCol, ballColor, 0);
        ballColor[3] = 1.0;

        // Expand tight screen-space bounding quad to cover smin radius + glow halo
        const pad = 64;
        bboxMinX = Math.max(0, minX - pad);
        bboxMinY = Math.max(0, minY - pad);
        bboxMaxX = Math.min(engineCtx.width, maxX + pad);
        bboxMaxY = Math.min(engineCtx.height, maxY + pad);
        ballCount = count;
        return true;
      },

      draw(ctx) {
        const gl = ctx.gl;
        if (!gl || !prog || ballCount < 2) return;
        if (bboxMaxX <= bboxMinX || bboxMaxY <= bboxMinY) return;

        gl.useProgram(prog);
        gl.uniform2f(uRes, ctx.width, ctx.height);
        gl.uniform4f(uBbox, bboxMinX, bboxMinY, bboxMaxX, bboxMaxY);
        gl.uniform1f(uLight, ctx.governor.getTheme() === 'light' ? 1.0 : 0.0);
        gl.uniform1f(uTime, simTime);
        gl.uniform1i(uCount, ballCount);
        gl.uniform4fv(uPosRad, ballPosRad);
        gl.uniform4fv(uCol, ballColor);

        gl.bindVertexArray(vao);
        gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4);
        ctx.restoreBlending();
      },

      onResize() {},

      onContextLost() {
        glRef = null;
        prog = null;
        bufQuad = null;
        vao = null;
        ballCount = 0;
      },

      onContextRestored(ctx) {
        mitosisEffect._inited = mitosisEffect.init(ctx);
      },

      dispose(ctx) {
        const gl = (ctx && ctx.gl) || glRef;
        releaseResources(gl);
        glRef = null;
        ballCount = 0;
      },
    };

    registerEffect(mitosisEffect);
  })();

"use client";

// Lab Map - 3D view: the LiDAR map of the lab (cloud3d.bin from the Studio API, same map frame as the
// 2D map), G1's live position and the destinations. Drag = turn, wheel = zoom, right-drag = move.

import { useEffect, useMemo, useState } from "react";
import { Canvas } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import { apiBase } from "@/lib/g1api";
import { glKind } from "@/lib/webgl";

type Pose = { x: number; y: number; yaw: number };
type Dest = { x: number; y: number; title_en: string };

// map frame (x forward, y left, z up) -> three.js (y up): (x, z, -y)
const toThree = (x: number, y: number, z = 0): [number, number, number] => [x, z, -y];

/** Can this browser draw 3D at all? (Chrome on the Jetson often has WebGL switched off.) */
function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    const gl = (c.getContext("webgl2") || c.getContext("webgl")) as WebGLRenderingContext | null;
    if (!gl) return false;
    gl.getExtension("WEBGL_lose_context")?.loseContext();   // free the test context again
    return true;
  } catch {
    return false;
  }
}

function parseCloud(buf: ArrayBuffer): Float32Array | null {
  const dv = new DataView(buf);
  if (buf.byteLength < 8 || String.fromCharCode(dv.getUint8(0), dv.getUint8(1), dv.getUint8(2), dv.getUint8(3)) !== "G1C3") {
    return null;
  }
  const n = Math.min(dv.getUint32(4, true), Math.floor((buf.byteLength - 8) / 6));
  const out = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    const o = 8 + i * 6;
    const x = dv.getInt16(o, true) / 100, y = dv.getInt16(o + 2, true) / 100, z = dv.getInt16(o + 4, true) / 100;
    out[i * 3] = x;
    out[i * 3 + 1] = z;
    out[i * 3 + 2] = -y;
  }
  return out;
}

function Cloud({ points }: { points: Float32Array }) {
  const geom = useMemo(() => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(points, 3));
    // colour by height: floor grey-green -> walls dark -> high light
    const colors = new Float32Array(points.length);
    const low = new THREE.Color("#9fb5ab"), mid = new THREE.Color("#4b5a63"), high = new THREE.Color("#c9d2d8");
    const c = new THREE.Color();
    for (let i = 0; i < points.length / 3; i++) {
      const h = points[i * 3 + 1];
      if (h < 0.15) c.copy(low);
      else c.copy(mid).lerp(high, Math.min(1, Math.max(0, (h - 0.15) / 2.2)));
      colors[i * 3] = c.r;
      colors[i * 3 + 1] = c.g;
      colors[i * 3 + 2] = c.b;
    }
    g.setAttribute("color", new THREE.BufferAttribute(colors, 3));
    g.computeBoundingSphere();
    return g;
  }, [points]);
  return (
    <points geometry={geom}>
      <pointsMaterial size={0.05} vertexColors sizeAttenuation />
    </points>
  );
}

function G1Marker({ pose }: { pose: Pose }) {
  const [x, y, z] = toThree(pose.x, pose.y);
  return (
    <group position={[x, y, z]} rotation={[0, pose.yaw, 0]}>
      <mesh position={[0, 0.65, 0]}>
        <cylinderGeometry args={[0.2, 0.2, 1.3, 20]} />
        <meshStandardMaterial color="#009b77" />
      </mesh>
      <mesh position={[0.35, 0.05, 0]} rotation={[0, 0, -Math.PI / 2]}>
        <coneGeometry args={[0.12, 0.3, 16]} />
        <meshStandardMaterial color="#009b77" />
      </mesh>
    </group>
  );
}

export default function LabMap3DView({ live, home, dests }: { live: Pose | null; home: Pose | null; dests: Dest[] }) {
  const [points, setPoints] = useState<Float32Array | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [gl] = useState(() => webglAvailable());
  const [soft] = useState(() => glKind() === "software");   // CPU 3D: 1x pixels, no smoothing

  useEffect(() => {
    if (!gl) return;
    let alive = true;
    fetch(`${apiBase()}/api/map/cloud3d.bin`, { cache: "no-store" })
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then((b) => {
        if (!alive) return;
        const p = parseCloud(b);
        if (p) setPoints(p);
        else setError("3D map has an unknown format");
      })
      .catch((e) => alive && setError(`3D map not available (${e instanceof Error ? e.message : e})`));
    return () => { alive = false; };
  }, [gl]);

  const center = useMemo<[number, number, number]>(() => {
    if (home) return toThree(home.x, home.y);
    if (!points || points.length < 3) return [0, 0, 0];
    let sx = 0, sz = 0;
    const n = points.length / 3;
    for (let i = 0; i < n; i++) { sx += points[i * 3]; sz += points[i * 3 + 2]; }
    return [sx / n, 0, sz / n];
  }, [points, home]);

  if (!gl) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <div className="max-w-[460px] rounded-lg border border-[#f2e2c4] bg-[#fffaf0] p-4 text-[13px] text-[#6b4a12]">
          <div className="font-bold">3D is switched off in this browser</div>
          <p className="mt-1">This browser has 3D graphics (WebGL) turned off, which is common on the Jetson. 2D works as usual.</p>
          <ul className="mt-2 list-disc pl-5">
            <li>Open Studio on another computer (laptop, Mac) – 3D works there, or</li>
            <li>Chrome: Settings → System → turn on “Use graphics acceleration when available”, restart Chrome,</li>
            <li>Firefox: about:config → <span data-no-translate>webgl.force-enabled</span> = true.</li>
          </ul>
        </div>
      </div>
    );
  }
  if (error) return <div className="flex h-full items-center justify-center text-[14px] text-[#b42020]">{error}</div>;
  if (!points) return <div className="flex h-full items-center justify-center text-[14px] text-[#657078]">Loading 3D map…</div>;

  return (
    <Canvas camera={{ position: [center[0] + 8, 14, center[2] + 14], fov: 50 }} style={{ background: "#f7f8f7" }}
      dpr={soft ? 1 : [1, 2]} gl={{ antialias: !soft }}>
      <ambientLight intensity={0.8} />
      <directionalLight position={[10, 20, 5]} intensity={0.6} />
      <Cloud points={points} />
      {live && <G1Marker pose={live} />}
      {home && (
        <mesh position={toThree(home.x, home.y, 0.02)} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[0.25, 0.35, 32]} />
          <meshBasicMaterial color="#36414b" side={THREE.DoubleSide} />
        </mesh>
      )}
      {dests.map((d) => (
        <mesh key={d.title_en + d.x} position={toThree(d.x, d.y, 0.3)}>
          <sphereGeometry args={[0.18, 16, 16]} />
          <meshStandardMaterial color="#d79616" />
        </mesh>
      ))}
      <OrbitControls target={center} makeDefault maxPolarAngle={Math.PI / 2.05} />
    </Canvas>
  );
}

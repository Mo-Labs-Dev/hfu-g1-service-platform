"use client";

import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { ContactShadows, useGLTF } from "@react-three/drei";
import { Suspense, useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { glKind } from "@/lib/webgl";

/** Software 3D (CPU): draw about 20 times per second instead of as fast as possible. */
function SlowTicker({ fps = 20 }: { fps?: number }) {
  const invalidate = useThree((st) => st.invalidate);
  useEffect(() => {
    const t = setInterval(() => invalidate(), 1000 / fps);
    return () => clearInterval(t);
  }, [invalidate, fps]);
  return null;
}

// Colours of the real Unitree G1 (official photo): gunmetal-silver shells almost everywhere,
// black head / neck + waist joint / wrists / hands / ankles / feet, light blue-white face ring.
const SILVER = new THREE.MeshStandardMaterial({ color: "#a9afb5", metalness: 0.55, roughness: 0.28 });
const DARK = new THREE.MeshStandardMaterial({ color: "#16191b", metalness: 0.3, roughness: 0.45 });
const HEAD = new THREE.MeshStandardMaterial({ color: "#0c0e10", metalness: 0.45, roughness: 0.15 });
const RUBBER = new THREE.MeshStandardMaterial({ color: "#141618", metalness: 0.05, roughness: 0.8 });

function materialFor(name: string): THREE.Material {
  if (name.includes("head")) return HEAD;
  if (name.includes("rubber_hand") || name.includes("ankle")) return RUBBER;              // hands, ankles + feet
  const dark = ["waist_yaw", "waist_roll", "wrist_pitch", "wrist_yaw", "logo"];
  if (dark.some((k) => name.includes(k))) return DARK;                                     // waist joint, wrist bands
  return SILVER;                       // torso, pelvis, hips, thighs, knees, shins, shoulders, arms, forearms
}

/** The blue light ring around G1's face visor. Model frame (x forward, z up): the head spans
 *  x -0.216..-0.076, y +-0.078, z 1.117..1.323 (read from g1.glb), so the ring sits on the face front. */
function FaceRing() {
  return (
    <group position={[-0.074, 0, 1.222]} scale={[1, 1, 1.3]}>
      <mesh rotation={[0, Math.PI / 2, 0]}>
        <torusGeometry args={[0.066, 0.0055, 8, 48]} />
        <meshStandardMaterial color="#bfeeff" emissive="#8fe3ff" emissiveIntensity={2.4} toneMapped={false} />
      </mesh>
    </group>
  );
}

function Robot() {
  const rotatingGroup = useRef<THREE.Group>(null);
  const { scene } = useGLTF("/models/g1.glb");

  useEffect(() => {
    scene.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;

      object.castShadow = true;
      object.receiveShadow = true;

      object.material = materialFor(object.name.toLowerCase());
    });
  }, [scene]);

  useFrame((_, delta) => {
    if (rotatingGroup.current) {
      // Slow continuous 360° rotation
      rotatingGroup.current.rotation.y += delta * 0.3;
    }
  });

  return (
    <group ref={rotatingGroup} position={[0, -0.78, 0]}>
      <group rotation={[-Math.PI / 2, 0, 0]}>
        <group scale={1.25}>
          <primitive object={scene} />
          <FaceRing />
        </group>
      </group>
    </group>
  );
}

function BlueGroundGlow() {
  return (
    <mesh
      position={[0, -1.76, 0]}
      rotation={[-Math.PI / 2, 0, 0]}
    >
      <circleGeometry args={[0.72, 64]} />

      <meshBasicMaterial
        color="#0077ff"
        transparent
        opacity={0.10}
        depthWrite={false}
      />
    </mesh>
  );
}

/** true when this browser/window can do WebGL (app windows on the Thor sometimes run without GPU). */
function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl2") || c.getContext("webgl") || c.getContext("experimental-webgl");
    if (gl && "getExtension" in gl) (gl as WebGLRenderingContext).getExtension("WEBGL_lose_context")?.loseContext();
    return !!gl;
  } catch {
    return false;
  }
}

// Start page: the still G1 picture (fast, never lags). The 3D model below stays available:
// set NEXT_PUBLIC_G1_3D_MODEL=1 to show the turning 3D robot again.
export default function G1Model() {
  if (process.env.NEXT_PUBLIC_G1_3D_MODEL !== "1") {
    return (
      <div className="flex h-full w-full items-center justify-center">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img src="/g1-robot.png" alt="Unitree G1" className="max-h-[80%] max-w-[80%] object-contain" />
      </div>
    );
  }
  return <G1Model3D />;
}

function G1Model3D() {
  const [gl, setGl] = useState<boolean | null>(null);
  const [light, setLight] = useState(false);          // software 3D -> light mode (no shadows, 1x pixels)
  useEffect(() => {
    setGl(webglAvailable());
    setLight(glKind() === "software");
  }, []);

  if (gl === null) return <div className="h-full w-full" />;
  if (!gl) {
    // no 3D in this window: show the robot picture instead of crashing the start page
    return (
      <div className="flex h-full w-full items-center justify-center">
        <img src="/g1-robot.png" alt="Unitree G1" className="max-h-[80%] max-w-[80%] object-contain" />
      </div>
    );
  }

  return (
    <div className="h-full w-full">
      <Canvas
        shadows={!light}
        frameloop={light ? "demand" : "always"}
        camera={{
          position: [0, 0.15, 5],
          fov: 30,
        }}
        gl={{
          antialias: !light,
          alpha: true,
          powerPreference: light ? "low-power" : "high-performance",
        }}
        dpr={light ? 1 : [1, 2]}
      >
        {light && <SlowTicker fps={20} />}
        {/* Normal studio lighting */}
        <ambientLight intensity={1.15} />

        <directionalLight
          position={[4, 6, 5]}
          intensity={2.5}
          castShadow={!light}
        />

        <directionalLight
          position={[-4, 3, 4]}
          intensity={1.2}
        />

        <directionalLight
          position={[0, 4, -5]}
          intensity={0.8}
        />

        {/* BLUE UNDERGLOW (soft - the robot keeps its real silver colour) */}

        <pointLight
          position={[-0.45, -1.25, 0.65]}
          color="#008cff"
          intensity={3}
          distance={3.5}
          decay={2}
        />

        <pointLight
          position={[0.45, -1.25, 0.65]}
          color="#008cff"
          intensity={3}
          distance={3.5}
          decay={2}
        />

        <pointLight
          position={[0, -0.75, -0.4]}
          color="#005eff"
          intensity={2}
          distance={3}
          decay={2}
        />

        <Suspense fallback={null}>
          <Robot />

          <BlueGroundGlow />

          {!light && (
            <ContactShadows
              position={[0, -1.78, 0]}
              opacity={0.25}
              scale={2.3}
              blur={2.5}
              far={2}
            />
          )}
        </Suspense>
      </Canvas>
    </div>
  );
}

useGLTF.preload("/models/g1.glb");
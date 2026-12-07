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

function Robot() {
  const rotatingGroup = useRef<THREE.Group>(null);
  const { scene } = useGLTF("/models/g1.glb");

  useEffect(() => {
    scene.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;

      object.castShadow = true;
      object.receiveShadow = true;

      const name = object.name.toLowerCase();

      // Dark mechanical parts
      if (
        name.includes("hip") ||
        name.includes("knee") ||
        name.includes("ankle") ||
        name.includes("waist") ||
        name.includes("shoulder") ||
        name.includes("elbow") ||
        name.includes("wrist") ||
        name.includes("rubber_hand") ||
        name.includes("pelvis")
      ) {
        object.material = new THREE.MeshStandardMaterial({
          color: "#30363a",
          roughness: 0.42,
          metalness: 0.5,
        });
      }

      // Metallic body
      if (
        name.includes("torso") ||
        name.includes("upper") ||
        name.includes("lower")
      ) {
        object.material = new THREE.MeshStandardMaterial({
          color: "#b8bec2",
          roughness: 0.3,
          metalness: 0.6,
        });
      }

      // Head
      if (name.includes("head")) {
        object.material = new THREE.MeshStandardMaterial({
          color: "#343a3e",
          roughness: 0.35,
          metalness: 0.55,
        });
      }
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
        <primitive object={scene} scale={1.25} />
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

export default function G1Model() {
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

        {/* BLUE UNDERGLOW */}

        <pointLight
          position={[-0.45, -1.25, 0.65]}
          color="#008cff"
          intensity={12}
          distance={3.5}
          decay={2}
        />

        <pointLight
          position={[0.45, -1.25, 0.65]}
          color="#008cff"
          intensity={12}
          distance={3.5}
          decay={2}
        />

        <pointLight
          position={[0, -0.75, -0.4]}
          color="#005eff"
          intensity={7}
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
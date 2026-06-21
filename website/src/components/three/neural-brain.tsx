"use client";

import { useMemo, useRef } from "react";
import { Canvas, useFrame } from "@react-three/fiber";
import { Float, Sparkles } from "@react-three/drei";
import * as THREE from "three";

function generateBrainPoints(count: number, radius: number) {
  const points: THREE.Vector3[] = [];
  for (let i = 0; i < count; i++) {
    const theta = Math.random() * Math.PI * 2;
    const phi = Math.acos(2 * Math.random() - 1);
    const r = radius * (0.82 + Math.random() * 0.18);
    const x = r * Math.sin(phi) * Math.cos(theta);
    const y = r * Math.sin(phi) * Math.sin(theta) * 0.82;
    const z = r * Math.cos(phi) * 1.05;
    points.push(new THREE.Vector3(x, y, z));
  }
  return points;
}

function buildConnections(points: THREE.Vector3[], maxDist: number, maxPerNode: number) {
  const positions: number[] = [];
  for (let i = 0; i < points.length; i++) {
    let connections = 0;
    for (let j = i + 1; j < points.length && connections < maxPerNode; j++) {
      if (points[i].distanceTo(points[j]) < maxDist) {
        positions.push(points[i].x, points[i].y, points[i].z, points[j].x, points[j].y, points[j].z);
        connections++;
      }
    }
  }
  return new Float32Array(positions);
}

function NeuralCore() {
  const groupRef = useRef<THREE.Group>(null);
  const points = useMemo(() => generateBrainPoints(420, 1.95), []);
  const linePositions = useMemo(() => buildConnections(points, 0.5, 2), [points]);
  const pointPositions = useMemo(() => {
    const arr = new Float32Array(points.length * 3);
    points.forEach((p, i) => {
      arr[i * 3] = p.x;
      arr[i * 3 + 1] = p.y;
      arr[i * 3 + 2] = p.z;
    });
    return arr;
  }, [points]);

  useFrame((state, delta) => {
    if (!groupRef.current) return;
    groupRef.current.rotation.y += delta * 0.14;
    groupRef.current.rotation.x = Math.sin(state.clock.elapsedTime * 0.18) * 0.1;
  });

  return (
    <group ref={groupRef}>
      <points>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[pointPositions, 3]} />
        </bufferGeometry>
        <pointsMaterial size={0.032} color="#22d3ee" transparent opacity={0.9} sizeAttenuation />
      </points>
      <lineSegments>
        <bufferGeometry>
          <bufferAttribute attach="attributes-position" args={[linePositions, 3]} />
        </bufferGeometry>
        <lineBasicMaterial color="#3b82f6" transparent opacity={0.18} />
      </lineSegments>
    </group>
  );
}

export function NeuralBrainScene() {
  return (
    <Canvas
      camera={{ position: [0, 0, 5.4], fov: 45 }}
      dpr={[1, 1.5]}
      gl={{ antialias: true, alpha: true }}
    >
      <ambientLight intensity={0.4} />
      <pointLight position={[5, 4, 5]} intensity={1.4} color="#22d3ee" />
      <pointLight position={[-5, -3, -4]} intensity={0.6} color="#3b82f6" />
      <Float speed={1.1} rotationIntensity={0.12} floatIntensity={0.5}>
        <NeuralCore />
      </Float>
      <Sparkles count={70} scale={6.5} size={2} speed={0.22} color="#60a5fa" opacity={0.45} />
    </Canvas>
  );
}

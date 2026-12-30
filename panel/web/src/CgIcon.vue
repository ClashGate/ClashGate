<script setup>
import {
  House, SquareArrowUpRight, Route, Shield, Braces,
  ArrowUpRight,
  ArrowLeftRight,
  ShieldCheck,
  Server,
  Settings,
  LogOut,
  RefreshCw,
  ArrowUp,
  Languages,
  Cloud,
  Lock,
  Check,
  Waypoints,
  Network,
  ChevronRight,
  ChevronUp,
  ChevronDown,
  Eye,
  EyeOff,
  ExternalLink,
  Info,
  Layers,
  Activity,
  Cpu,
  Globe,
  Clock,
  X,
} from '@lucide/vue'

const icons = {
  house: House,
  navOut: SquareArrowUpRight, navRoute: Route, navCluster: Network, navCert: Shield, navCustom: Braces,
  outbound: ArrowUpRight,
  convert: ArrowLeftRight,
  shield: ShieldCheck,
  server: Server,
  settings: Settings,
  logout: LogOut,
  refresh: RefreshCw,
  up: ArrowUp,
  lang: Languages,
  cloud: Cloud,
  lock: Lock,
  check: Check,
  routing: Waypoints,
  cluster: Network,
  chevron: ChevronRight,
  chevUp: ChevronUp,
  chevDown: ChevronDown,
  eye: Eye,
  eyeOff: EyeOff,
  external: ExternalLink,
  info: Info,
  layers: Layers,
  activity: Activity,
  cpu: Cpu,
  globe: Globe,
  clock: Clock,
  x: X,
}

defineProps({
  name: { type: String, required: true },
  stroke: { type: Number, default: 1.75 },
  size: { type: Number, default: 16 },
})
</script>

<template>
  <component :is="icons[name]" :size="size" :stroke-width="stroke" class="shrink-0" aria-hidden="true" />
</template>

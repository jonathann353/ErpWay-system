export const colors = {
  bg: '#0A0A0C',
  bgElevado: '#101014',
  surface: '#17171C',
  surfaceAlt: '#202027',
  surfaceViva: '#26262F',
  border: '#2C2C35',
  text: '#F7F7F3',
  muted: '#A9A9B3',
  mutedFraco: '#6E6E78',
  accent: '#FFC400',
  accentClaro: '#FFD94D',
  accentEscuro: '#C79400',
  onAccent: '#161300',
  danger: '#FF5252',
  success: '#2ECC71',
  info: '#4DA3FF',
} as const;

export const spacing = { xs: 6, sm: 10, md: 16, lg: 24, xl: 32, xxl: 44 } as const;
export const radius = { sm: 12, md: 18, lg: 26, xl: 34 } as const;

export const sombra = {
  shadowColor: '#000000',
  shadowOpacity: 0.45,
  shadowRadius: 18,
  shadowOffset: { width: 0, height: 10 },
  elevation: 8,
} as const;

export const glowAmarelo = {
  shadowColor: colors.accent,
  shadowOpacity: 0.35,
  shadowRadius: 22,
  shadowOffset: { width: 0, height: 8 },
  elevation: 10,
} as const;

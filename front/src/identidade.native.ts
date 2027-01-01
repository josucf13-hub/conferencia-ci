// São dois apps instalados do mesmo projeto (#126), e cada um tem a marca dele. O instalador lê o ícone em app.config.js.
export const FRETE = process.env.EXPO_PUBLIC_APP !== 'nota';
export const MARCA = FRETE
  ? { nome: 'Fechou Frete', linhas: 'Fechou Frete', simbolo: require('../assets/frete/simbolo.png'), claro: require('../assets/frete/simbolo.png') }
  : { nome: 'Nota Fácil Caminhoneiro', linhas: 'Nota Fácil\nCaminhoneiro', simbolo: require('../assets/simbolo.png'), claro: require('../assets/simbolo-claro.png') };

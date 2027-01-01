import { AVISOS, comValidade, exata, type Leitura, type Ponto } from './ponto';

const OPCOES = { enableHighAccuracy: true, maximumAge: 0, timeout: 20000 };
const leitura = ({ coords: c }: GeolocationPosition): Leitura => ({
  latitude: c.latitude, longitude: c.longitude, accuracy: c.accuracy, velocidade: c.speed, simulada: false, // o navegador não conta
});

/** A posição de agora, pelo navegador, com o erro que vier; nada de posição guardada. No app instalado: onde-estou.native.ts. */
export const lerPosicao = () =>
  new Promise<Leitura>((pronto, falhou) => {
    if (!globalThis.navigator?.geolocation) return falhou(new Error(AVISOS.semPosicao));
    navigator.geolocation.getCurrentPosition(
      (p) => pronto(leitura(p)),
      (e) => falhou(new Error(e.code === 1 ? AVISOS.negada : AVISOS.semPosicao)), // 1: PERMISSION_DENIED
      OPCOES,
    );
  });

export const ondeEstou = async (): Promise<Ponto> => exata(await lerPosicao());

/** Segue a posição com a tela aberta, só se a pessoa já liberou: não pede permissão. Devolve como parar. */
export async function acompanhar(ver: (l: Leitura) => void) {
  const permissao = await globalThis.navigator?.permissions?.query({ name: 'geolocation' }).catch(() => undefined);
  if (permissao?.state !== 'granted') return () => {};
  const { chegou, parar } = comValidade(ver);
  const id = navigator.geolocation.watchPosition((p) => chegou(leitura(p)), () => {}, OPCOES);
  return () => {
    parar();
    navigator.geolocation.clearWatch(id);
  };
}

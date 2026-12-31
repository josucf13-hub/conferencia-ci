import { Accuracy, getCurrentPositionAsync, getForegroundPermissionsAsync, requestForegroundPermissionsAsync, watchPositionAsync, type LocationObject } from 'expo-location';

import { AVISOS, exata, type Leitura } from './ponto';

const leitura = ({ coords: c, mocked }: LocationObject): Leitura => ({
  latitude: c.latitude, longitude: c.longitude, accuracy: c.accuracy, velocidade: c.speed, simulada: !!mocked,
});

/** A posição de agora, no app instalado, com o erro que vier. A permissão é pedida no toque e vale só com o app aberto. */
export async function lerPosicao() {
  if (!(await requestForegroundPermissionsAsync()).granted) throw new Error(AVISOS.negada);
  return leitura(
    await getCurrentPositionAsync({ accuracy: Accuracy.Highest }).catch(() => {
      throw new Error(AVISOS.semPosicao);
    }),
  );
}

export const ondeEstou = async () => exata(await lerPosicao());

/** Segue a posição com a tela aberta, só se a pessoa já liberou: não pede permissão. Devolve como parar. */
export async function acompanhar(ver: (l: Leitura) => void) {
  if (!(await getForegroundPermissionsAsync()).granted) return () => {};
  const seguindo = await watchPositionAsync({ accuracy: Accuracy.High, timeInterval: 5000 }, (p) => ver(leitura(p)));
  return () => seguindo.remove();
}

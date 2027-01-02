// O ponto no mapa de cada Parada (#94b). A API é rota.frete.carga: sugerir_ponto e marcar_ponto.
import { Linking } from 'react-native';

import { pedir } from './servidor';

export type Ponto = { latitude: number; longitude: number };
/** O que o aparelho disse: `accuracy` é o tamanho do erro, em metros; `velocidade`, em metros por segundo;
 * `lida`, a hora em que chegou à tela que segue a posição. */
export type Leitura = Ponto & { accuracy: number | null; velocidade: number | null; simulada: boolean; lida?: number };

/** Como o servidor recebe. Sem o tamanho do erro a posição não prova nada: vai como imprecisa. */
export const paraEnviar = (l: Leitura) => ({ latitude: l.latitude, longitude: l.longitude, precisao: l.accuracy ?? 99_999, simulada: l.simulada });

const VALIDADE = 30_000;
/** Com o celular dormindo ou o GPS desligado depois, a tela fica com a última: passado o prazo, não diz onde ele está. */
export const recente = (l: Leitura) => Date.now() - (l.lida ?? 0) < VALIDADE;

/** Parado, o aparelho pode não mandar leitura nova: passados 30 segundos, a velocidade da última não vale mais. */
export function comValidade(ver: (l: Leitura) => void) {
  let prazo: ReturnType<typeof setTimeout> | undefined;
  return {
    chegou(leitura: Leitura) {
      const l = { ...leitura, lida: Date.now() };
      clearTimeout(prazo);
      prazo = setTimeout(() => ver({ ...l, velocidade: null }), VALIDADE);
      ver(l);
    },
    parar: () => clearTimeout(prazo),
  };
}

const COLE = 'Ou cole a localização copiada do mapa.';
export const AVISOS = {
  negada: `Este aparelho não deixou ver a localização. Libere a localização para o Fechou Frete nos ajustes e toque de novo. ${COLE}`,
  semPosicao: `Este aparelho não soube dizer onde você está com precisão. Ligue o GPS e tente de novo a céu aberto. ${COLE}`,
};

/** Com erro acima de 500 m, o raio do check-in, a posição não serve de portão. */
export function exata({ latitude, longitude, accuracy }: Ponto & { accuracy: number | null }): Ponto {
  if ((accuracy ?? Infinity) > 500) throw new Error(AVISOS.semPosicao);
  return { latitude, longitude };
}

export const abrirNoMapa = ({ latitude, longitude }: Ponto) => Linking.openURL(`https://www.google.com/maps/search/?api=1&query=${latitude},${longitude}`);

/** Um pedaço do mapa (rota.frete.mapa.pedaco) em data URL, o formato que atravessa do app instalado para o WebView. */
export async function buscarDoMapa(caminho: string): Promise<string> {
  const resposta = await pedir(`/api/method/rota.frete.mapa.pedaco?caminho=${encodeURIComponent(caminho)}`, { method: 'GET' });
  if (!resposta.ok) throw new Error('O mapa não respondeu.');
  const conteudo = await resposta.blob();
  return new Promise((pronto, falhou) => {
    const leitor = new FileReader();
    leitor.onload = () => pronto(leitor.result as string);
    leitor.onerror = () => falhou(new Error('O mapa não respondeu.'));
    leitor.readAsDataURL(conteudo);
  });
}

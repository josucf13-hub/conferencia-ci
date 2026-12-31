// A posição do caminhão para a Empresa do Frete (#103). Só busca no toque: cada consulta fica registrada para quem dirige.
import { Suspense, useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { Botao, useAcao } from './componentes';
import { quando } from './frete';
import { Mapa } from './mapa-ao-abrir';
import { Aviso, botoes, e } from './pecas';
import { buscarDoMapa, type Ponto } from './ponto';
import { NoMapa } from './ponto-da-parada';
import { cor } from './tema';
import { distancia, type ParadaDaViagem } from './viagem';

type Posicao = Ponto & { precisao_m: number; hora: string; simulada: number };
const ALTURA = 320;

export function OndeEsta({ viagem }: { viagem: string }) {
  const [posicao, setPosicao] = useState<Posicao | null>();
  const [semMapa, setSemMapa] = useState(false);
  const { erro, ocupado, agir } = useAcao();
  return (
    <View style={{ gap: 12 }}>
      <Botao e={botoes} texto={posicao ? 'Atualizar a posição' : 'Ver onde está o caminhão'} ocupado={ocupado} acao={() => agir(async () => setPosicao((await chamar('rota.frete.localizacao.ver', { viagem })).posicao))} />
      <Text style={e.apoio}>A consulta fica registrada, e quem dirige pode ver quem consultou.</Text>
      <Aviso texto={erro} />
      {posicao === null && <Text role="status" style={e.apoio}>Não há posição para mostrar agora. A localização no trajeto é opcional e depende de sinal. Acompanhe pelas Paradas e pela previsão de chegada.</Text>}
      {!!posicao && (
        <>
          <Text role="status" style={e.apoio}>
            {`Última posição: ${quando(posicao.hora)}, com erro de até ${distancia(Math.max(posicao.precisao_m, 10))}.${posicao.simulada ? ' O aparelho informou uma localização simulada.' : ''}`}
          </Text>
          {semMapa ? <NoMapa ponto={posicao} rotulo="Abrir a posição no mapa" /> : (
            <View style={{ height: ALTURA }}>
              <Suspense fallback={<Text style={e.apoio}>Abrindo o mapa...</Text>}>
                <Mapa
                  key={posicao.hora}
                  nome="posição do caminhão"
                  centro={posicao}
                  raio={5000}
                  altura={ALTURA}
                  cor={cor.acao}
                  buscar={buscarDoMapa}
                  falhou={async () => setSemMapa(true)}
                  dom={{ style: { height: ALTURA }, scrollEnabled: false }}
                />
              </Suspense>
            </View>
          )}
        </>
      )}
    </View>
  );
}

/** A previsão e o atraso de uma Parada, que o servidor calcula com ou sem a localização. */
export function Previsao({ p }: { p: ParadaDaViagem }) {
  if (!p.atrasada && !p.previsao) return null;
  const partes = [p.previsao && !p.chegada && `Previsão de chegada: ${quando(p.previsao)}.`, p.atrasada && `Atrasada: a janela ia até ${quando(p.janela_fim)}.`];
  const texto = partes.filter(Boolean).join(' ');
  return p.atrasada ? <Aviso tom="aviso" texto={texto} /> : <Text style={e.apoio}>{texto}</Text>;
}

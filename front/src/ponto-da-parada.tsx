import { Suspense, useEffect, useRef, useState, type ReactNode } from 'react';
import { Pressable, Text, View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, useAcao } from './componentes';
import { Mapa } from './mapa-ao-abrir';
import { ondeEstou } from './onde-estou';
import { Aviso, botoes, e } from './pecas';
import { abrirNoMapa, buscarDoMapa, type Ponto } from './ponto';
import { cor } from './tema';
import * as br from './formatos';

type Guardado = Ponto & { endereco: string; municipio: string; uf: string };
type Sugestoes = { cep: string; sugerido: (Ponto & { raio_m: number; area: string; municipio: string; uf: string }) | null; guardados: Guardado[] };
export type Marcado = { latitude?: number; longitude?: number; aviso?: string | null };

// Um mapa por vez: cada um segura memória de vídeo, e o app roda em Android de 2 GB.
let fecharOutro = () => {};

const soLetras = (t: string) => t.normalize('NFD').replace(/[^a-z]/gi, '').toUpperCase();

const ALTURA = 320;

/** `nome`: o que o leitor de tela diz, quando a tela repete o mesmo texto. */
export function NoMapa({ ponto, rotulo, nome = rotulo }: { ponto: Ponto; rotulo: string; nome?: string }) {
  return (
    <Pressable role="link" aria-label={nome} onPress={() => abrirNoMapa(ponto)}>
      <Text style={e.linkTexto}>{rotulo}</Text>
    </Pressable>
  );
}

/** O local exato da coleta ou da entrega (#94b): a Empresa sempre confirma, pelo ponto do CEP, por onde está ou colando do mapa. */
export function PontoDaParada({ nome, cep, municipio, uf, marcado, mudar }: { nome: string; cep: string; municipio: string; uf: string; marcado: Marcado; mudar: (m: Marcado & Partial<Guardado>) => void }) {
  const [sugestoes, setSugestoes] = useState<Sugestoes>();
  const [colado, setColado] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const [mapa, setMapa] = useState<'aberto' | 'fechado' | 'falhou'>('fechado');
  const [noMapa, setNoMapa] = useState<Ponto & { aviso: string | null }>(); // onde o marcador parou, já conferido
  const arrasto = useAcao();
  const vez = useRef(0); // só vale a resposta do último arrasto
  const digitos = cep.replace(/\D/g, '');

  useEffect(() => {
    if (digitos.length !== 8) return;
    let atual = true;
    const mostrar = (s: Omit<Sugestoes, 'cep'>) => {
      if (!atual) return;
      setSugestoes({ cep: digitos, ...s });
      abrirMapa();
    };
    // Sem a sugestão (servidor fora, por exemplo), a Empresa ainda marca o local pelos outros jeitos.
    chamar('rota.frete.carga.sugerir_ponto', { cep: digitos }).then(mostrar, () => mostrar({ sugerido: null, guardados: [] }));
    return () => {
      atual = false;
    };
  }, [digitos]);

  const marcar = (dados: () => Promise<object> | object) => {
    agir(async () => {
      mudar(await chamar('rota.frete.carga.marcar_ponto', { cep: digitos, ...(await dados()) }));
      setColado('');
    });
  };
  const abrirMapa = () => {
    fecharOutro();
    fecharOutro = () => setMapa('fechado');
    vez.current++;
    setNoMapa(undefined);
    setMapa('aberto');
  };
  const mover = (latitude: number, longitude: number) => {
    const minha = ++vez.current;
    setNoMapa(undefined); // o ponto de antes não vale mais, nem se este for recusado
    return arrasto.agir(async () => {
      const ponto = await chamar('rota.frete.carga.marcar_ponto', { cep: digitos, latitude, longitude });
      if (minha === vez.current) setNoMapa(ponto);
    });
  };
  // Só avisa: há CEP que serve a mais de um município, e a tabela guarda o que tem mais endereços.
  const doCep = sugestoes?.cep === digitos ? sugestoes.sugerido : null;
  const outro = !!doCep && !!municipio.trim() && uf.length === 2 && (soLetras(doCep.municipio) !== soLetras(municipio) || doCep.uf !== uf);
  const caixa = (conteudo: ReactNode) => (
    <View style={{ gap: 12, marginBottom: 12 }}>
      <Text style={e.forte}>{`Local exato da ${nome}`}</Text>
      {outro && (
        <Aviso tom="aviso" texto={`O CEP ${br.cep(cep)} é de ${doCep.municipio}/${doCep.uf}, e você escreveu ${municipio}/${uf}. Confira o CEP e o município.`} />
      )}
      {conteudo}
    </View>
  );

  if (digitos.length !== 8) return caixa(<Text style={e.apoio}>{`Digite o CEP da ${nome} para marcar o local no mapa.`}</Text>);
  if (marcado.latitude !== undefined && marcado.longitude !== undefined) {
    const ponto = { latitude: marcado.latitude, longitude: marcado.longitude };
    return caixa(
      <>
        <Text role="status" style={e.apoio}>{`Local da ${nome} confirmado: ${ponto.latitude}, ${ponto.longitude}`}</Text>
        <Aviso tom="aviso" texto={marcado.aviso ?? ''} />
        <NoMapa ponto={ponto} rotulo={`Abrir no mapa o local da ${nome}`} />
        <Botao e={botoes} texto={`Trocar o local da ${nome}`} acao={() => (abrirMapa(), mudar({}))} secundario />
      </>,
    );
  }
  if (sugestoes?.cep !== digitos) return caixa(<Text style={e.apoio}>Procurando o ponto do CEP...</Text>);
  const { sugerido, guardados } = sugestoes;
  return caixa(
    <>
      <Text style={e.apoio}>
        {sugerido
          ? sugerido.raio_m > 500
            ? `O ponto sugerido é aproximado: este CEP cobre uma área de ${sugerido.area} em volta dele. Marque o portão.`
            : `Este CEP cobre uma área de ${sugerido.area} em volta do ponto sugerido. Confira no mapa se é o portão.`
          : `Não temos um ponto para este CEP. Marque o local da ${nome} de um destes jeitos.`}
      </Text>
      {mapa === 'aberto' && (
        <>
          <Text style={e.apoio}>Arraste o marcador ou toque no mapa até o portão. Dois dedos movem o mapa.</Text>
          <View style={{ height: ALTURA }}>
            <Suspense fallback={<Text style={e.apoio}>Abrindo o mapa...</Text>}>
              <Mapa
                key={digitos}
                nome={nome}
                centro={sugerido && { latitude: sugerido.latitude, longitude: sugerido.longitude }}
                raio={sugerido?.raio_m ?? 0}
                altura={ALTURA}
                cor={cor.acao}
                buscar={buscarDoMapa}
                mover={mover}
                falhou={async () => setMapa('falhou')}
                dom={{ style: { height: ALTURA }, scrollEnabled: false }}
              />
            </Suspense>
          </View>
          <Aviso texto={arrasto.erro} />
          {!!noMapa && (
            <>
              <Text role="status" style={e.apoio}>{`Marcador em ${noMapa.latitude}, ${noMapa.longitude}. Falta confirmar.`}</Text>
              <Aviso tom="aviso" texto={noMapa.aviso ?? ''} />
              <Botao secundario e={botoes} texto={`Usar o ponto do mapa na ${nome}`} acao={() => mudar(noMapa)} />
            </>
          )}
        </>
      )}
      {mapa === 'falhou' && <Text role="status" style={e.apoio}>{`O mapa não abriu. Marque o local da ${nome} de um dos jeitos abaixo.`}</Text>}
      {mapa !== 'aberto' && <Botao e={botoes} texto={`Abrir o mapa da ${nome}`} acao={abrirMapa} secundario />}
      <Text role="heading" aria-level={3} style={e.forte}>{`Marcar a ${nome} sem arrastar no mapa`}</Text>
      {guardados.map((g) => (
        <Botao key={g.endereco} secundario e={botoes} texto={`Usar o local guardado: ${g.endereco}`} acao={() => mudar({ ...g, aviso: null })} />
      ))}
      {!!sugerido && (
        <>
          <NoMapa ponto={sugerido} rotulo={`Abrir no mapa o ponto sugerido da ${nome}`} />
          <Botao secundario e={botoes} texto={`Usar o ponto sugerido na ${nome}`} acao={() => mudar({ latitude: sugerido.latitude, longitude: sugerido.longitude, aviso: null })} />
        </>
      )}
      <Botao secundario e={botoes} texto={`Usar onde estou na ${nome}`} acao={() => marcar(ondeEstou)} ocupado={ocupado} />
      <Text style={e.apoio}>Ou cole a localização copiada do mapa: os números, como -16.68, -49.26, ou o link comprido.</Text>
      <Campo e={botoes} rotulo={`Localização da ${nome} copiada do mapa`} valor={colado} mudar={setColado} />
      <Botao secundario e={botoes} texto={`Usar a localização colada na ${nome}`} acao={() => marcar(() => ({ colado }))} ocupado={ocupado} />
      <Aviso texto={erro} />
    </>,
  );
}

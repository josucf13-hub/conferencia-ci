// Repassar o Frete a um TAC (#114): a Transportadora publica a mesma Carga, com o valor que ela paga e o piso dele.
import { router, useLocalSearchParams } from 'expo-router';
import { useCallback, useRef, useState } from 'react';
import { View } from 'react-native';

import { chamar } from '../../api';
import { Carregando, OssoDados, OssoPlaca } from '../../carregando';
import { Botao, Campo, Escolha, useAcao } from '../../componentes';
import { dinheiro } from '../../dinheiro';
import { FECHADO, MODALIDADES, O_QUE_E, quando, quilometros, quilos, real } from '../../frete';
import { BlocoDaParada, daEntrega, doServidor, FORMAS, parada, type Parada } from '../../parada';
import { Aviso, BotaoLink, botoes, Dados, daEscolha, Lembretes, Placa, Tela, Texto, Titulo, Valor, Voltar } from '../../pecas';
import { useAoVoltar } from '../../reler';

const API = 'rota.frete.repasse.';
const MDFE = { '0': 'Eu, a Transportadora', '1': 'O TAC que leva' };
type DoRepasse = {
  rota: string; impedimento?: string | null; avisos: string[]; carga?: string | null; tipo_carga: string; produto: string; peso_kg: number; eixos: number; veiculo_exigido: string;
  coleta_inicio: string; coleta_fim: string; distancia_km: number; na_estrada?: boolean; entregas?: any[]; feitas?: { municipio: string; uf: string; entregue_em: string }[];
};

export default function RepassarFrete() {
  const { f } = useLocalSearchParams<{ f?: string }>();
  const [tela, setTela] = useState<DoRepasse>();
  const [x, setX] = useState({ valor: '', adiantamento: '', forma_de_pagamento: 'PIX', prazo_dias_uteis: '', eixos: '', veiculo_exigido: '', estadia_tonelada_hora: '', modalidade: 'Candidatura', mdfe_de_quem_leva: '0' });
  const [coleta, setColeta] = useState<Parada>(parada('Coleta'));
  const [entregas, setEntregas] = useState<Parada[]>([]); // as que faltam, na carga que parou no caminho
  const [falhou, setFalhou] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const aberto = useRef<string>(undefined);
  const vez = useRef(0); // só vale a última leitura
  const ler = useCallback(async () => {
    if (!f) return;
    const minha = ++vez.current;
    try {
      const t: DoRepasse = await chamar(`${API}abrir`, { frete: f });
      if (minha !== vez.current) return;
      setTela(t);
      setFalhou('');
      if (aberto.current === f) return; // na volta para a tela, o que está sendo preenchido fica
      aberto.current = f;
      if (t.na_estrada) setEntregas((t.entregas ?? []).map(daEntrega));
      setX((antes) => ({ ...antes, eixos: String(t.eixos), veiculo_exigido: t.veiculo_exigido }));
    } catch (motivo) {
      if (minha !== vez.current) return;
      const { message } = motivo as Error;
      setFalhou(message);
      if (message === FECHADO) setTela(undefined);
    }
  }, [f]);
  useAoVoltar(ler);
  const campo = (rotulo: string, chave: keyof typeof x, extra = {}) => <Campo e={botoes} rotulo={rotulo} valor={x[chave]} mudar={(v) => setX({ ...x, [chave]: v })} {...extra} />;
  const valor = Number(dinheiro(x.valor)) || 0;
  const adiantamento = Number(dinheiro(x.adiantamento)) || 0;
  const publicar = () => agir(async () => {
    const nova = await chamar(`${API}publicar`, {
      ...x, frete: f, valor: dinheiro(x.valor), adiantamento: dinheiro(x.adiantamento), estadia_tonelada_hora: dinheiro(x.estadia_tonelada_hora), mdfe_de_quem_leva: Number(x.mdfe_de_quem_leva),
      ...(tela?.na_estrada ? { paradas: doServidor([coleta, ...entregas]) } : {}),
    });
    router.replace({ pathname: '/frete/carga', params: { c: nova.name } });
  });
  return (
    <Tela estreita>
      {falhou !== FECHADO && <Voltar href="/frete/fretes" texto="Voltar a Meus Fretes" />}
      <Titulo>Repassar a um TAC</Titulo>
      <Aviso texto={f ? falhou : 'Falta escolher o Frete. Abra o Frete em Meus Fretes e toque em Repassar a um TAC.'} />
      {!!f && !tela && !falhou && <Carregando oque="Abrindo o Frete"><OssoPlaca><OssoDados n={4} /></OssoPlaca></Carregando>}
      {!tela && !!falhou && falhou !== FECHADO && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={ler} />}
      {!!tela && (
        <Placa titulo={tela.rota}>
          <Dados
            linhas={[
              ['Carga', `${tela.tipo_carga}, ${tela.produto}`], ['Peso', quilos(tela.peso_kg)],
              ...(tela.na_estrada ? [] : [['Distância', quilometros(tela.distancia_km)] as [string, string], ['Coleta', `De ${quando(tela.coleta_inicio)} até ${quando(tela.coleta_fim)}`] as [string, string]]),
            ]}
          />
          <Aviso tom="aviso" texto={tela.impedimento ?? ''} />
          {!!tela.carga && <BotaoLink secundario href={{ pathname: '/frete/carga', params: { c: tela.carga } }} texto="Ver o repasse publicado" icone="package" />}
        </Placa>
      )}
      {!!tela && !tela.impedimento && (
        <>
          <Placa titulo="O que você assume" fala={tela.avisos.join(' ')}>
            <Lembretes itens={tela.avisos} />
            <Texto apoio>O repasse é uma Carga sua: vai ao Mural ou, no Convite, só a quem você convidar. O TAC não vê quem é o Embarcador nem quanto você recebe, e só recebe os endereços quando fechar.</Texto>
          </Placa>
          {!!tela.feitas?.length && (
            <Placa titulo="Já entregue">
              <Dados linhas={tela.feitas.map((p) => [`${p.municipio}/${p.uf}`, quando(p.entregue_em)])} />
              <Texto apoio>Estas entregas ficam no seu Frete, com o canhoto e o CT-e. Vai ao outro TAC só o que falta.</Texto>
            </Placa>
          )}
          {tela.na_estrada && (
            <Placa titulo="Onde a carga está">
              <Aviso tom="aviso" texto="O caminhão anterior parou no caminho. Na coleta, informe onde a carga está agora: esse endereço aparece no Mural." />
              <BlocoDaParada titulo="Coleta" p={coleta} mudar={setColeta} />
              {entregas.map((p, i) => (
                <BlocoDaParada key={i} titulo={entregas.length > 1 ? `Entrega ${i + 1}` : 'Entrega'} p={p} mudar={(novo) => setEntregas((atual) => atual.map((y, n) => (n !== i ? y : typeof novo === 'function' ? novo(y) : novo)))} />
              ))}
            </Placa>
          )}
          <Placa titulo="Valor e pagamento do TAC">
            {campo('Valor que você paga ao TAC (R$)', 'valor', { formato: 'dinheiro' })}
            <Texto apoio>O piso da ANTT é calculado para o TAC. Ele vale mesmo que o seu Frete tenha saído por menos.</Texto>
            {campo('Adiantamento (R$)', 'adiantamento', { formato: 'dinheiro' })}
            <Texto apoio>Sem adiantamento, digite 0. No Aceite imediato, o adiantamento e o prazo são obrigatórios.</Texto>
            <Escolha e={daEscolha} rotulo="Forma de pagamento" opcoes={FORMAS} valor={x.forma_de_pagamento} mudar={(forma_de_pagamento) => setX({ ...x, forma_de_pagamento })} />
            {campo('Prazo para pagar (dias úteis, no máximo 30)', 'prazo_dias_uteis', { keyboardType: 'number-pad' })}
            {campo('Estadia por tonelada e hora (R$), se combinada', 'estadia_tonelada_hora', { formato: 'dinheiro' })}
          </Placa>
          <Placa titulo="Caminhão e documentos">
            {campo('Eixos do conjunto', 'eixos', { keyboardType: 'number-pad' })}
            {campo('Veículo exigido', 'veiculo_exigido')}
            <Escolha e={daEscolha} rotulo="Quem emite o MDF-e da viagem" opcoes={MDFE} valor={x.mdfe_de_quem_leva} mudar={(mdfe_de_quem_leva) => setX({ ...x, mdfe_de_quem_leva })} />
            {MODALIDADES.map((m) => <Texto key={m} apoio>{`${m}: ${O_QUE_E[m]}`}</Texto>)}
            <Escolha e={daEscolha} rotulo="Modalidade" opcoes={Object.fromEntries(MODALIDADES.map((m) => [m, m]))} valor={x.modalidade} mudar={(modalidade) => setX({ ...x, modalidade })} />
          </Placa>
          {valor > 0 && (
            <View role="group" aria-label="Confira antes de publicar">
              <Placa titulo="Confira antes de publicar">
                <Valor>{real(valor)}</Valor>
                <Dados
                  linhas={[
                    ['Adiantamento', adiantamento ? real(adiantamento) : 'Sem adiantamento'],
                    ...(valor >= adiantamento ? [['O resto', `${real(valor - adiantamento)} ${Number(x.prazo_dias_uteis) ? `em até ${x.prazo_dias_uteis} dias úteis` : 'à vista'}, por ${x.forma_de_pagamento}`] as [string, string]] : []),
                    ['Modalidade', x.modalidade],
                  ]}
                />
              </Placa>
            </View>
          )}
          <Aviso texto={erro} />
          <Botao e={botoes} icone="send" texto="Publicar o repasse" ocupado={ocupado} acao={publicar} />
        </>
      )}
    </Tela>
  );
}

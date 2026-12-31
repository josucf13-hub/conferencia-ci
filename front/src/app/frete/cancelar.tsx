// Cancelar um Frete (#108, #127): o motivo, quem paga o quê e o que acontece depois, tudo antes do botão. Depois de cancelado,
// primeiro o que falta resolver, com a hora limite, e o que fica para acertar.
// API: rota.frete.cancelamento.
import { useLocalSearchParams } from 'expo-router';
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Text, View } from 'react-native';

import { chamar } from '../../api';
import { ACancelar, AEncerrar } from '../../ciot';
import { Botao, Campo, Escolha, Resumo, useAcao } from '../../componentes';
import { EstadiasDevidas, type EstadiaDevida } from '../../estadia';
import { FECHADO, quando, type Ciot } from '../../frete';
import { Aviso, BotaoLink, botoes, Carregando, Coluna, Dados, daEscolha, Duas, e, LinkTexto, Placa, SeloDoFrete, Tela, Texto, Titulo, Voltar } from '../../pecas';
import { useNaVolta } from '../../reler';
import { ORecurso, type Recurso } from '../../recurso';
import { Trecho, type Conta } from '../../trecho';

const API = 'rota.frete.cancelamento.';
const DE_QUEM: Record<string, string> = {
  Contratado: 'A culpa fica com quem leva a Carga.', Publicador: 'A culpa fica com a Empresa que publicou.', Ninguém: 'Este motivo não conta contra ninguém.',
};
type Lado = 'Contratante' | 'Contratado';
type Cancelamento = {
  lado: Lado; motivo: string; culpa: string; pedido_em: string; situacao: 'Com quem emite' | 'Aberta' | 'Mantido' | 'Concluído'; acao?: string | null;
  limite?: string | null; o_que_falta?: string | null; resposta?: string | null; nota?: string | null; para_o_contador?: string | null; conta?: Conta | null;
  estadias: EstadiaDevida[]; espera_desde?: string | null; espera_ate?: string | null; espera_devolucao: 0 | 1; devolvida_em?: string | null;
};
type DoFrete = {
  frete: string; situacao: string; lado: Lado; rota: string; motivos: Record<string, string>; impedimento?: string | null; cancelamento?: Cancelamento | null;
  a_encerrar: Ciot[]; a_cancelar: Ciot[];
  na_estrada?: boolean; recurso?: Recurso | null; // #109
  externo?: boolean; // #107: quem contratou não usa o app
};

export default function Cancelar() {
  const { f: frete } = useLocalSearchParams<{ f: string }>();
  const [tela, setTela] = useState<DoFrete>();
  const { erro, ocupado, agir, calado } = useAcao();
  const vez = useRef(0); // a leitura que ficou para trás não passa por cima da resposta de uma ação
  const abrir = useCallback(async () => {
    const esta = ++vez.current;
    const t = await chamar(`${API}abrir`, { frete });
    if (esta === vez.current) setTela(t);
  }, [frete]);
  const ler = useCallback(() => agir(abrir), [agir, abrir]);
  const pedir = (metodo: string, dados = {}) => agir(async () => {
    const t = await chamar(API + metodo, { frete, ...dados });
    vez.current++;
    setTela(t);
  });
  useEffect(() => void ler(), [ler]);
  useNaVolta(() => calado(abrir)); // também na volta da Nota

  const c = tela?.cancelamento;
  const titulo = <Titulo>{c ? 'Cancelamento do Frete' : 'Cancelar o Frete'}</Titulo>;
  if (erro === FECHADO) return <Tela estreita>{titulo}<Aviso texto={erro} /></Tela>;
  const motivos = Object.keys(tela?.motivos ?? {});
  const ciots = !!tela && !!(tela.a_cancelar.length + tela.a_encerrar.length) && (
    <Placa titulo="CIOT">
      <ACancelar frete={tela.frete} ciots={tela.a_cancelar} depois={ler} />
      <AEncerrar frete={tela.frete} ciots={tela.a_encerrar} cancelado depois={ler} />
    </Placa>
  );
  return (
    <Tela estreita={!c}>
      <Voltar href="/frete/fretes" texto="Voltar a Meus Fretes" />
      {titulo}
      {!!tela && (
        <View style={e.entre}>
          <View style={e.divideLinha}><Texto>{`Frete de ${tela.rota}`}</Texto></View>
          <SeloDoFrete situacao={tela.situacao} />
        </View>
      )}
      {(!tela || !motivos.length) && <Aviso texto={erro} />}
      {!tela && !erro && <Carregando texto="Abrindo o Frete." />}
      {!tela && !!erro && <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" ocupado={ocupado} acao={ler} />}
      {!!tela && !c && !!tela.impedimento && <Aviso tom="aviso" texto={tela.impedimento} />}
      {!!tela && !c && !!motivos.length && <Pedido tela={tela} erro={erro} ocupado={ocupado} pedir={pedir} />}
      {!!tela && !!c && <OCancelamento c={c} externo={!!tela.externo} naEstrada={!!tela.na_estrada} lado={tela.lado} ocupado={ocupado} pedir={pedir} recurso={tela.recurso} frete={tela.frete} ler={ler}>{ciots}</OCancelamento>}
      {!c && ciots}
    </Tela>
  );
}


/** O pedido: o motivo, com a culpa; quem paga o quê; o que acontece depois; e só então o botão, com a confirmação. */
function Pedido({ tela, erro, ocupado, pedir }: { tela: DoFrete; erro: string; ocupado: boolean; pedir: (metodo: string, dados: object) => void }) {
  const [escolhido, setMotivo] = useState('');
  const motivo = tela.motivos[escolhido] ? escolhido : ''; // a leitura de agora pode ter tirado este motivo da lista
  const [para, setPara] = useState('');
  const [cep, setCep] = useState('');
  const [confirmando, setConfirmando] = useState(false);
  const daEmpresa = tela.lado === 'Contratante';
  const escolheDestino = !!tela.na_estrada && daEmpresa;
  const levaPara = escolheDestino && para === 'novo' ? cep.replace(/\D/g, '') : '';
  const falta = !motivo ? 'escolha o motivo' : escolheDestino && !para ? 'diga para onde vai a mercadoria' : escolheDestino && para === 'novo' && levaPara.length !== 8 ? 'escreva o CEP do novo destino' : '';
  const quemPaga = [
    tela.externo ? 'Não há multa no app. O trecho já feito você acerta com quem contratou.' : 'Não há multa no app. O adiantamento já pago e o trecho já feito ficam para vocês acertarem.',
    ...(escolheDestino ? ['A Empresa paga o trecho já feito. Paga também a volta ou o novo destino, por fora do valor do Frete.'] : []),
    'Se o caminhão esperou na coleta, a espera fica registrada para o acerto.',
  ];
  return (
    <>
      <Placa>
        <Escolha e={daEscolha} rotulo="Por que você está cancelando?" opcoes={Object.fromEntries(Object.keys(tela.motivos).map((m) => [m, m]))} valor={motivo} mudar={(m) => { setMotivo(m); setConfirmando(false); }} />
        {!!motivo && !tela.externo && <Aviso tom="info" texto={DE_QUEM[tela.motivos[motivo]]} />}
      </Placa>
      {escolheDestino && (
        <Placa>
          <Escolha e={daEscolha} rotulo="Para onde vai a mercadoria que está na estrada?" opcoes={{ volta: 'Volta para a coleta', novo: 'Vai para outro endereço' }} valor={para} mudar={(x) => { setPara(x); setConfirmando(false); }} />
          {para === 'novo' && <Campo e={botoes} rotulo="CEP do novo destino" formato="cep" valor={cep} mudar={setCep} />}
        </Placa>
      )}
      <Placa titulo="Quem paga o quê" ouvir="Quem paga o quê" fala={quemPaga.join(' ')}>
        {quemPaga.map((t) => <Texto key={t}>{t}</Texto>)}
      </Placa>
      <Placa titulo="O que acontece depois">
        <Texto>{tela.externo ? 'O app não avisa quem contratou.' : 'O outro lado é avisado, com o motivo.'}</Texto>
        <Texto>Se já houver documento emitido, o Frete só cai depois de resolvidos os documentos. O app mostra a hora limite. Se eles não forem resolvidos a tempo, a plataforma decide.</Texto>
        {!tela.externo && <Texto>Se houver CIOT, o app diz a quem gerou o que fazer com ele.</Texto>}
        {daEmpresa && <Texto>Se a mercadoria já foi coletada, a Carga só pode ir com outro caminhão depois da devolução.</Texto>}
      </Placa>
      <Aviso texto={erro} />
      {!!falta && <Texto apoio>{`Para continuar, ${falta}.`}</Texto>}
      {!falta && !confirmando && <Botao e={botoes} texto="Cancelar o Frete" ocupado={ocupado} acao={() => setConfirmando(true)} />}
      {!falta && confirmando && (
        <Placa>
          <Text role="alert" style={e.forte}>{`${tela.externo ? 'O app não avisa quem contratou' : 'O outro lado será avisado'}, e você não consegue desfazer. Quer mesmo cancelar?`}</Text>
          <Botao e={botoes} texto="Sim, cancelar" ocupado={ocupado} acao={() => pedir('cancelar', { motivo, novo_destino: levaPara || undefined })} />
          <Botao e={botoes} secundario texto="Voltar" ocupado={ocupado} acao={() => setConfirmando(false)} />
        </Placa>
      )}
    </>
  );
}

type Feito = { c: Cancelamento; externo: boolean; naEstrada: boolean; lado: Lado; ocupado: boolean; pedir: (metodo: string) => void; recurso?: Recurso | null; frete: string; ler: () => Promise<unknown>; children: ReactNode };

/** Depois de pedido: primeiro o que falta e de quem é a vez; depois o acerto. */
function OCancelamento({ c, externo, naEstrada, lado, ocupado, pedir, recurso, frete, ler, children }: Feito) {
  const pendente = c.situacao === 'Com quem emite' || c.situacao === 'Aberta';
  const marcaNfse = lado === 'Contratado' && c.acao === 'Cancelar a NFS-e';
  const devolver = !pendente && !!c.espera_devolucao;
  const acerta = !!c.espera_desde || !!c.estadias.length || !!c.conta || !pendente;
  return (
    <Duas>
      <Coluna>
        {pendente && (
          <Placa titulo="Falta resolver os documentos">
            <Texto>{c.o_que_falta}</Texto>
            <Dados linhas={[['Hora limite', quando(c.limite!)]]} />
            {c.situacao === 'Aberta' && <Aviso tom="info" texto="A plataforma já está com o caso e vai decidir. Quem emite ainda pode resolver." />}
            {marcaNfse && <Botao e={botoes} texto="Já cancelei a NFS-e" ocupado={ocupado} acao={() => pedir('cancelei_nfse')} />}
            {!!c.nota && c.acao !== 'Esperar' && <BotaoLink secundario={marcaNfse} href={{ pathname: '/nota', params: { nome: c.nota } }} texto="Abrir a Nota" />}
          </Placa>
        )}
        {!pendente && c.lado !== lado && c.culpa === (lado === 'Contratante' ? 'Publicador' : lado) && (
          <Aviso tom="aviso" texto="Quem pôs a culpa em você foi o outro lado. Ela só conta na sua Reputação depois de 48 horas, e até lá você pode contestar.">
            <LinkTexto href="/frete/reputacao" texto="Ver ou contestar em Reputação" />
          </Aviso>
        )}
        {children}
        {!!c.resposta && <Aviso tom="info" texto={`Decisão da plataforma: ${c.resposta}`} />}
        {!!c.para_o_contador && <Aviso tom="aviso" texto={c.para_o_contador} />}
        {devolver && (
          <Placa titulo="Devolução da mercadoria">
            {c.devolvida_em ? <Dados linhas={[['Mercadoria devolvida em', quando(c.devolvida_em)]]} /> : (
              <>
                <Texto>A mercadoria já tinha sido coletada. A Carga só pode ir com outro caminhão depois da devolução.</Texto>
                {lado === 'Contratante' && <Botao e={botoes} texto="A mercadoria foi devolvida" ocupado={ocupado} acao={() => pedir('devolvida')} />}
              </>
            )}
          </Placa>
        )}
        {acerta && (
          <Placa titulo="O acerto">
            {!!c.espera_desde && <Resumo e={botoes} rotulo="Espera na coleta, registrada para o acerto" valor={`De ${quando(c.espera_desde)} a ${quando(c.espera_ate!)}`} />}
            <EstadiasDevidas estadias={c.estadias} />
            {!!c.conta && <Trecho conta={c.conta} comVolta={c.lado === 'Contratante' && naEstrada} />}
            {!pendente && <LinkTexto href="/frete/pagamentos" texto="Ver o acerto em Pagamentos" />}
          </Placa>
        )}
        {!!recurso && (!!recurso.pedido || recurso.pode) && <Placa><ORecurso frete={frete} r={recurso} cancelado depois={ler} /></Placa>}
      </Coluna>
      <Coluna estreita>
        <Placa titulo="O pedido">
          <Resumo e={botoes} rotulo="Quem cancelou" valor={c.lado === 'Contratante' ? 'A Empresa que contratou' : 'Quem leva a Carga'} />
          <Resumo e={botoes} rotulo="Motivo" valor={externo ? c.motivo : `${c.motivo}. ${DE_QUEM[c.culpa]}`} />
          <Resumo e={botoes} rotulo="Pedido em" valor={quando(c.pedido_em)} />
        </Placa>
      </Coluna>
    </Duas>
  );
}

// Quem dirige a Viagem (#112): a Transportadora, ou o Caminhoneiro com 2 ou 3 caminhões, escolhe a pessoa e o caminhão.
// Aparece na Viagem e em Atribuir Frete (#127).
import type { Href } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { View } from 'react-native';

import { DaAgenda } from './agenda';
import { chamar } from './api';
import { Bloco, Carregando, OssoCampos, OssoPlaca } from './carregando';
import { DoApp } from './ciot';
import { Botao, Campo, Escolha, useAcao } from './componentes';
import { asPlacas, quando, type Agenda, type CiotPeloApp } from './frete';
import { Aviso, botoes, daEscolha, e, LinkTexto, Marcar, Placa, Recolhido, Situacao, Texto } from './pecas';
import { useNaVolta } from './reler';
import type { Viagem } from './viagem';
import { porque } from './mensagem';
import * as br from './formatos';

const API = 'rota.frete.atribuicao.';
const EU = 'eu';
const MAXIMO_DE_REBOQUES = 3; // o servidor recusa mais
type Opcoes = {
  situacao: string; pode_mudar: boolean; eu_dirijo: boolean; atual?: string | null; motorista?: string | null; responder_ate?: string | null;
  motoristas: { name: string; nome: string; situacao: string; aviso?: string | null }[];
  veiculos: { name: string; tipo: string; placa: string }[]; veiculo: string; reboques: string[]; placas: string; agenda?: Agenda; ciot?: CiotPeloApp | null;
  recusas?: { nome: string; motivo?: string | null; quando: string }[];
};
const ativosDe = (o: Opcoes) => o.motoristas.filter((m) => m.situacao === 'Ativo');

/** `naTela`: em Atribuir Frete ela é o assunto da tela, e diz que está buscando e o que falhou. */
export function Atribuir({ v, mudou, naTela }: { v: Pick<Viagem, 'name' | 'carga' | 'situacao' | 'frete'>; mudou: () => unknown; naTela?: boolean }) {
  const [o, setO] = useState<Opcoes>();
  const [quem, setQuem] = useState('');
  const [veiculo, setVeiculo] = useState('');
  const [reboques, setReboques] = useState<string[]>([]);
  const [destinatario, setDestinatario] = useState('');
  const [falhou, setFalhou] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const vez = useRef(0); // só vale a última resposta: a leitura que saiu antes de atribuir não volta por cima
  const lida = useRef<Opcoes>(undefined);
  const antes = ['A atribuir', 'Aguardando Motorista', 'Atribuída'].includes(v.situacao);

  const mostrar = useCallback((nova: Opcoes) => {
    lida.current = nova;
    setO(nova);
    setQuem(nova.motorista ?? (nova.atual ? EU : ''));
    setVeiculo(nova.veiculo);
    setReboques(nova.reboques);
  }, []);
  const ler = useCallback(async () => {
    const minha = ++vez.current;
    try {
      const nova: Opcoes = await chamar(`${API}opcoes`, { viagem: v.name });
      if (minha !== vez.current) return;
      setFalhou('');
      const de = lida.current;
      if (!de || de.situacao !== nova.situacao || de.motorista !== nova.motorista || de.atual !== nova.atual) return mostrar(nova);
      // Na volta para a tela, a mesma atribuição: a escolha que está sendo feita fica, se ainda existe.
      lida.current = nova;
      setO((x) => ({ ...nova, agenda: x?.agenda }));
      // O caminhão trocado em outra tela, ou por outra pessoa, vale mais que o que estava aqui: mandar o antigo desfaria a troca.
      if (de.veiculo !== nova.veiculo || [...de.reboques].sort().join() !== [...nova.reboques].sort().join()) {
        setVeiculo(nova.veiculo);
        setReboques(nova.reboques);
      }
      setQuem((q) => (q === EU || ativosDe(nova).some((m) => m.name === q) ? q : ''));
    } catch (motivo) {
      if (minha === vez.current) setFalhou(porque(motivo)); // na Viagem, sem sinal, ela abre da cópia e isto espera
    }
  }, [mostrar, v.name]);
  useEffect(() => {
    if (antes) void ler();
  }, [antes, ler, v.situacao]);
  useNaVolta(() => antes && ler());

  if (!antes) return null;
  if (!o) {
    if (!naTela) return null;
    return falhou ? (
      <>
        <Aviso texto={falhou} />
        <Botao e={botoes} secundario icone="refresh-cw" texto="Tentar de novo" acao={ler} />
      </>
    ) : <Carregando oque="Buscando os seus motoristas e caminhões"><OssoPlaca><OssoCampos n={2} /><Bloco /></OssoPlaca></Carregando>;
  }
  const ativos = ativosDe(o);
  const motoristas: Href = naTela ? { pathname: '/frete/motoristas', params: { f: v.frete } } : '/frete/motoristas'; // de Atribuir Frete, a volta é para este Frete
  // Um caminhão só, sem motorista: quem dirige é o próprio Caminhoneiro, e não há o que escolher.
  if (o.eu_dirijo && !ativos.length && o.situacao === 'Atribuída')
    return naTela ? (
      <Placa titulo="Quem dirige">
        <Situacao situacao={o.situacao} texto={`Você dirige, com ${asPlacas(o.placas)}.`} />
        <Texto apoio>Para mandar outra pessoa, cadastre o motorista e espere ele aceitar o convite.</Texto>
        <LinkTexto href={motoristas} texto="Cadastrar um motorista" />
      </Placa>
    ) : null;

  const escolha = { viagem: v.name, motorista: quem === EU ? null : quem, veiculo, reboques };
  const atribuir = () =>
    agir(async () => {
      if (!quem) throw new Error('Escolha quem dirige.');
      vez.current++;
      const nova: Opcoes = await chamar(`${API}atribuir`, { ...escolha, ...(destinatario && { destinatario }) });
      vez.current++;
      if (nova.agenda) return setO(nova); // não mudou nada: a escolha feita fica na tela, com o motivo
      mostrar(nova);
      await mudou();
    });
  // O motivo da agenda era da outra escolha: com outra pessoa ou outro caminhão, a conta é outra.
  const mudar = <T,>(guardar: (x: T) => void) => (x: T) => {
    guardar(x);
    setO({ ...o, agenda: undefined });
  };
  const doTipo = (tipo: string) => o.veiculos.filter((x) => x.tipo === tipo);
  const escolhido = ativos.find((m) => m.name === quem);
  const trocouCaminhao = veiculo !== o.veiculo || [...reboques].sort().join() !== [...o.reboques].sort().join();
  const formulario = (
    <View style={e.pilha}>
      {!ativos.length && <Aviso tom="aviso" texto="Nenhum motorista seu aceitou o convite ainda." />}
      <Escolha
        e={daEscolha}
        rotulo="Motorista"
        opcoes={{ ...(o.eu_dirijo ? { [EU]: 'Eu dirijo' } : {}), ...Object.fromEntries(ativos.map((m) => [m.name, m.nome])) }}
        valor={quem}
        mudar={mudar(setQuem)}
      />
      {!!escolhido?.aviso && <Aviso tom="aviso" texto={escolhido.aviso} />}
      <Escolha e={daEscolha} rotulo="Caminhão" opcoes={Object.fromEntries(doTipo('Tração').map((x) => [x.name, br.placa(x.placa)]))} valor={veiculo} mudar={mudar(setVeiculo)} />
      {!!doTipo('Reboque').length && (
        <View>
          {doTipo('Reboque').map((x) => (
            <Marcar key={x.name} texto={`Reboque ${br.placa(x.placa)}`} marcado={reboques.includes(x.name)}
              mudar={(marcou) => mudar(setReboques)(marcou ? [...reboques, x.name].slice(0, MAXIMO_DE_REBOQUES) : reboques.filter((r) => r !== x.name))} />
          ))}
        </View>
      )}
      {trocouCaminhao && <Texto apoio>Outro caminhão, ou outros reboques, refaz o piso da ANTT e pede outro CIOT e outro Vale-Pedágio.</Texto>}
      {!!o.ciot?.posso && !o.ciot.gerando && (
        <>
          <Texto apoio>O CIOT sai no mesmo toque, com este caminhão.</Texto>
          {o.ciot.pede_destinatario && <Campo e={botoes} rotulo="CPF ou CNPJ de quem recebe a carga" formato="documento" valor={destinatario} mudar={setDestinatario} />}
        </>
      )}
      {!!o.agenda && (
        <DaAgenda carga={v.carga} agenda={o.agenda} mudou={atribuir} veiculo={veiculo} reboques={reboques} troca enviar={(pedido) => chamar(`${API}pedir_revisao`, { ...escolha, pedido })} />
      )}
      <Aviso texto={erro} />
      <Botao e={botoes} secundario={!!o.atual} icone={quem === EU ? 'truck' : 'send'} texto={quem === EU ? 'Eu dirijo esta Viagem' : `Mandar ${escolhido ? `para ${escolhido.nome}` : 'a Viagem'}`} acao={atribuir} ocupado={ocupado} />
      <LinkTexto href={motoristas} texto="Meus motoristas" />
    </View>
  );
  const espera = o.situacao === 'Aguardando Motorista';
  return (
    <Placa titulo="Quem dirige">
      {o.atual ? (
        <>
          <Situacao viva situacao={o.situacao} texto={espera ? `${o.atual} tem até ${quando(o.responder_ate!)} para aceitar.` : `${o.atual}, com ${asPlacas(o.placas)}.`} />
          {espera && <Texto apoio>{`Vai com ${asPlacas(o.placas)}. Se recusar ou não responder, a Viagem volta para você.`}</Texto>}
        </>
      ) : <Texto>Escolha quem vai dirigir. A pessoa responde em até 2 horas.</Texto>}
      {o.recusas?.map((r) => (
        <Aviso key={r.quando} tom="aviso" texto={`${r.nome} disse que não pode ir, em ${quando(r.quando)}. ${r.motivo ? `Motivo: ${r.motivo}. Só o Gestor da frota e ele leem o motivo.` : 'O motivo aparece só para o Gestor.'}`} />
      ))}
      {!!o.ciot && <DoApp app={o.ciot} />}
      {o.atual ? <Recolhido key={`${o.atual}-${o.responder_ate}`} titulo="Trocar quem dirige">{formulario}</Recolhido> : formulario}
    </Placa>
  );
}

import { useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, Resumo, useAcao } from './componentes';
import { Foto } from './foto';
import { horaParada, quando, real, toneladas, type EstadiaAEmitir } from './frete';
import { Aviso, botoes, e as folha, LinkTexto } from './pecas';
import { sha256, type Estadia, type ParadaDaViagem } from './viagem';

const junto = { gap: 12 };
const tempo = (horas: number) => {
  const minutos = Math.round(horas * 60);
  return `${Math.floor(minutos / 60)} h${minutos % 60 ? ` ${String(minutos % 60).padStart(2, '0')} min` : ''}`;
};
const conta = (e: Estadia) =>
  `${tempo(e.horas)} parado${e.desconto_horas ? `, menos ${tempo(e.desconto_horas)}` : ''}, vezes ${toneladas(e.capacidade_kg)} de capacidade, vezes ${real(e.valor_tonelada_hora)} por tonelada e hora`;

/** A capacidade que a conta usa, à vista até o caminhão sair: é o prazo da Empresa para contestar. */
export function CapacidadeDaParada({ viagem, p, depois }: { viagem: string; p: ParadaDaViagem; depois: () => Promise<unknown> }) {
  const [motivo, setMotivo] = useState<string>();
  const { erro, ocupado, agir } = useAcao();
  const c = p.capacidade;
  if (!c || c.saiu || p.saida) return null;
  const contestar = () => agir(async () => {
    await chamar('rota.frete.estadia.contestar_capacidade', { viagem, parada: p.parada, motivo });
    setMotivo(undefined);
    await depois();
  });
  return (
    <View role="group" aria-label={`Capacidade do caminhão na ${p.tipo.toLowerCase()}`} style={junto}>
      <Text style={folha.apoio}>{`Conjunto do caminhão: ${horaParada(c)}`}</Text>
      {!!c.contestacao && (
        <Text role="status" style={folha.apoio}>
          {`A Empresa contestou a capacidade: ${c.contestacao}\nO caminhão sai normalmente. Se houver Estadia aqui, ela fica fora da Nota até a plataforma conferir o documento do caminhão.`}
        </Text>
      )}
      {c.pode_contestar && motivo === undefined && (
        <>
          <Text style={folha.apoio}>{`Se a capacidade não está certa, conteste antes de o caminhão sair da ${p.tipo.toLowerCase()}. Depois disso, vale este número.`}</Text>
          <Botao secundario e={botoes} texto="Contestar a capacidade" acao={() => setMotivo('')} />
        </>
      )}
      {c.pode_contestar && motivo !== undefined && (
        <>
          <Campo e={botoes} rotulo="Por que a capacidade não está certa?" valor={motivo} mudar={setMotivo} linhas />
          <Botao e={botoes} texto="Enviar a contestação da capacidade" ocupado={ocupado} acao={contestar} />
          <Botao secundario e={botoes} texto="Voltar" ocupado={ocupado} acao={() => setMotivo(undefined)} />
        </>
      )}
      <Aviso texto={erro} />
    </View>
  );
}

/** A Estadia da Parada (#105), com a conta à mostra para os dois lados. O servidor calcula; o Motorista não recebe valor. */
export function EstadiaDaParada({ p, depois }: { p: ParadaDaViagem; depois?: () => Promise<unknown> }) {
  const [motivo, setMotivo] = useState<string>();
  const [fotografando, setFotografando] = useState(false);
  const { erro, ocupado, agir } = useAcao();
  const e = p.estadia;
  if (!e || (e.situacao === 'Contando' && p.saida)) return null; // o Liberado ainda está só neste aparelho
  const contestar = () => agir(async () => {
    await chamar('rota.frete.estadia.contestar', { estadia: e.name, motivo });
    setMotivo(undefined);
    await depois?.();
  });
  const mandar = async (foto: string) => {
    await chamar('rota.frete.estadia.mandar_documento', { estadia: e.name, foto, foto_hash: await sha256(foto) });
    setFotografando(false);
    await depois?.();
  };
  return (
    <View role="group" aria-label={`Estadia na ${p.tipo.toLowerCase()}`} style={junto}>
      {e.situacao === 'Contando' ? (
        <Text role="status" style={folha.apoio}>
          {e.valor ? `Estadia contando. Na última atualização: ${real(e.valor)} (${conta(e)}).` : `A Estadia começa a contar em ${quando(e.conta_desde!)}, com ${tempo(e.carencia_horas)} de espera.`}
          {e.capacidade_kg ? '' : ' Falta a capacidade do veículo no cadastro: o app não vai calcular o valor.'}
        </Text>
      ) : (
        <>
          <Text role="status" style={folha.forte}>{`Estadia: ${e.valor ? `${real(e.valor)}. ` : ''}${SITUACAO[e.situacao] ?? e.situacao}.`}</Text>
          <Text style={folha.apoio}>
            {!e.valor ? `${tempo(e.horas)} parado. Faltava a capacidade do veículo no cadastro, e o app não calculou o valor.` : `Conta: ${conta(e)}.`}
          </Text>
          {!!e.valor && (!!e.contestavel || e.situacao !== 'A acertar') && <Text style={folha.apoio}>{e.motivos ? `Atenção no registro. ${e.motivos}.` : e.contestacao_da_capacidade ? 'Fora da primeira Nota, porque a Empresa contestou a capacidade.' : 'Chegada e saída registradas no local, com sinal: não aceita contestação.'}</Text>}
          {e.situacao === 'Valendo' && !e.contestacao && !!e.contestar_ate && (
            <Text style={folha.apoio}>{`${e.pode_contestar ? 'Você pode contestar' : 'A Empresa pode contestar'} até ${quando(e.contestar_ate)}.`}</Text>
          )}
          {!!e.contestacao && <Text style={folha.apoio}>{`A Empresa contestou: ${e.contestacao}`}</Text>}
          {!!e.contestacao_da_capacidade && <Text style={folha.apoio}>{`A Empresa contestou a capacidade: ${e.contestacao_da_capacidade}`}</Text>}
          {e.situacao === 'Contestada' && <Text style={folha.apoio}>{`A plataforma decide ${e.contestacao_da_capacidade ? 'pelo documento do caminhão' : 'pelo registro'} até ${quando(e.decidir_ate!)}.`}</Text>}
          {e.situacao === 'Contestada' && !!e.documentos && <Text style={folha.apoio}>{`${e.documentos === 1 ? '1 foto do documento enviada' : `${e.documentos} fotos do documento enviadas`}. Só a plataforma e quem mandou abrem.`}</Text>}
          {!!e.pode_mandar_documento && !fotografando && (
            <>
              <Text style={folha.apoio}>Mande a foto do documento do caminhão, e uma de cada reboque, com a capacidade legível. A Empresa não vê a foto.</Text>
              <Botao e={botoes} texto={e.documentos ? 'Mandar outra foto' : 'Fotografar o documento'} acao={() => setFotografando(true)} />
            </>
          )}
          {!!e.pode_mandar_documento && fotografando && <Foto pedido="Fotografe o documento do caminhão (CRLV), com a capacidade legível." aoTirar={mandar} cancelar={() => setFotografando(false)} />}
          {!!e.resposta && <Text style={folha.apoio}>{`Decisão da plataforma: ${e.resposta}`}</Text>}
          {!!e.nota && <Text style={folha.apoio}>{`Nota só da Estadia: ${e.nota.situacao}.`}</Text>}
          {!!e.nota?.nota && <AEmitir tipo={p.tipo} nota={e.nota.nota} emitir_ate={e.nota.emitir_ate} />}
        </>
      )}
      {!!e.pode_contestar && motivo === undefined && <Botao secundario e={botoes} texto="Contestar a Estadia" acao={() => setMotivo('')} />}
      {!!e.pode_contestar && motivo !== undefined && (
        <>
          <Campo e={botoes} rotulo="Por que a espera registrada não está certa?" valor={motivo} mudar={setMotivo} linhas />
          <Botao e={botoes} texto="Enviar a contestação" ocupado={ocupado} acao={contestar} />
          <Botao secundario e={botoes} texto="Voltar" ocupado={ocupado} acao={() => setMotivo(undefined)} />
        </>
      )}
      <Aviso texto={erro} />
    </View>
  );
}

/** A Nota da Estadia, ou do complemento do frete, que o app deixou pronta (#106), na Viagem e em Meus Fretes. Só chega a quem emite. */
export const AEmitir = ({ tipo, nota, emitir_ate, valor }: Omit<EstadiaAEmitir, 'valor' | 'emitir_ate'> & { valor?: number; emitir_ate?: string | null }) => (
  <View style={junto}>
    {!!emitir_ate && <Aviso tom="aviso" texto={`Falta emitir a Nota ${doQue(tipo)}${valor ? `, de ${real(valor)}` : ''}, até ${quando(emitir_ate)}.`} />}
    <LinkTexto href={{ pathname: '/nota', params: { nome: nota } }} texto={`Abrir a Nota ${doQue(tipo)}`} />
  </View>
);
const doQue = (tipo: EstadiaAEmitir['tipo']) => (tipo === 'Frete' ? 'do complemento do frete' : `da Estadia na ${tipo.toLowerCase()}`);

const SITUACAO: Record<string, string> = { 'A acertar': 'A acertar entre as partes', Valendo: 'Fora da primeira Nota', Contestada: 'Contestada', Negada: 'Não vale', 'No documento': 'Já está na Nota', Paga: 'Paga' };

export type EstadiaDevida = Pick<Estadia, 'situacao' | 'valor' | 'horas'> & { tipo: 'Coleta' | 'Entrega' };

/** A espera que continua devida no Frete cancelado (#108), no Cancelamento e em Pagamentos. O Motorista não recebe esta lista. */
export const EstadiasDevidas = ({ estadias }: { estadias: EstadiaDevida[] }) => (
  <>
    {estadias.map((e) => (
      <Resumo key={e.tipo} e={folha} rotulo={`Estadia na ${e.tipo.toLowerCase()}, ${tempo(e.horas)} parado`}
        valor={!e.valor ? 'Sem a capacidade do veículo no cadastro. Combinem o valor entre vocês.'
          : `${real(e.valor)}${e.situacao === 'Contestada' ? '. Contestada: fica fora da soma até a plataforma decidir.' : e.situacao === 'Paga' ? ', já paga' : ''}`} />
    ))}
  </>
);

// O recurso do Contratado (#109): 48 horas para discutir o valor e a culpa; a plataforma decide, e a carga pode seguir. A API é
// rota.frete.recurso.
import { useState } from 'react';
import { Text, View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, Resumo, useAcao } from './componentes';
import { quando, real } from './frete';
import { Aviso, botoes, e, Texto } from './pecas';

export type Recurso = {
  pode: boolean; ate: string;
  pedido?: {
    situacao: 'Aberta' | 'Mantida' | 'Revista'; motivo: string; pedido_em: string; decidir_ate: string; valor_antes: number; valor_devido: number; volta_antes: number;
    valor_da_volta: number; culpa_antes?: string | null; culpa?: string | null; resposta?: string | null; decidido_em?: string | null;
  } | null;
};

const DE_QUEM: Record<string, string> = { Contratado: 'de quem leva', Publicador: 'da Empresa', Ninguém: 'de ninguém' };

export function ORecurso({ frete, r, cancelado, depois }: { frete: string; r: Recurso; cancelado?: boolean; depois: () => Promise<unknown> }) {
  const [motivo, setMotivo] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const p = r.pedido;
  if (!p && !r.pode) return null;
  return (
    <View style={{ width: '100%', gap: 14 }}>
      <Text role="heading" aria-level={2} style={e.tituloPlaca}>Recurso</Text>
      {!p && (
        <>
          <Texto apoio>{`Não concorda com o valor${cancelado ? ' ou com a culpa' : ''}? Recorra até ${quando(r.ate)}. A plataforma decide só isso: a escolha da Empresa vale, e a carga pode seguir.`}</Texto>
          <Campo e={botoes} rotulo="O que não está certo" valor={motivo} mudar={setMotivo} linhas maxLength={2000} />
          <Botao e={botoes} secundario texto="Recorrer" ocupado={ocupado || !motivo.trim()} acao={() => agir(async () => { await chamar('rota.frete.recurso.recorrer', { frete, motivo }); await depois(); })} />
        </>
      )}
      {!!p && (
        <>
          <Resumo e={e} rotulo="O que quem levou escreveu" valor={p.motivo} />
          {p.situacao === 'Aberta' && <Text role="status" style={e.texto}>{`A plataforma decide até ${quando(p.decidir_ate)}. Enquanto isso, valem os valores desta tela, e a carga pode seguir.`}</Text>}
          {p.situacao === 'Mantida' && <Text role="status" style={e.texto}>A plataforma decidiu: fica como estava.</Text>}
          {p.situacao === 'Revista' && (
            <>
              <Text role="status" style={e.texto}>A plataforma decidiu e mudou:</Text>
              {p.valor_devido !== p.valor_antes && <Resumo e={e} rotulo="Valor do trecho" valor={`de ${real(p.valor_antes)} para ${real(p.valor_devido)}`} />}
              {p.valor_da_volta !== p.volta_antes && <Resumo e={e} rotulo="Volta ou novo destino" valor={`de ${real(p.volta_antes)} para ${real(p.valor_da_volta)}`} />}
              {p.culpa !== p.culpa_antes && <Resumo e={e} rotulo="Culpa" valor={DE_QUEM[p.culpa ?? ''] ?? ''} />}
            </>
          )}
          {!!p.resposta && <Texto apoio>{`O que a plataforma conferiu: ${p.resposta}`}</Texto>}
        </>
      )}
      <Aviso texto={erro} />
    </View>
  );
}

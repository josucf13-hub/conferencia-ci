import { useState } from 'react';
import { View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, useAcao } from './componentes';
import { quando, type Agenda } from './frete';
import { Aviso, botoes, e, Texto } from './pecas';

/** Por que a agenda não deixa fechar, o pedido de revisão por uma pessoa e a resposta dela (#96). `enviar`: outro caminho do pedido, na atribuição (#112). */
export function DaAgenda({ carga, agenda, mudou, veiculo, reboques, junto, troca, enviar }: { carga: string; agenda: Agenda; mudou: () => Promise<unknown>; veiculo: string | null; reboques: string[]; junto?: string | null; troca?: boolean; enviar?: (pedido: string) => Promise<unknown> }) {
  const { erro, ocupado, agir } = useAcao();
  const [pedido, setPedido] = useState('');
  const { motivo, revisao } = agenda;
  const pedir = () =>
    agir(async () => {
      await (enviar ? enviar(pedido) : chamar('rota.frete.agenda.pedir_revisao', { carga, pedido, veiculo, reboques, ...(junto ? { junto } : {}) }));
      await mudou();
    });
  return (
    <View style={e.pilha}>
      <Aviso texto={motivo ?? ''} />
      {revisao ? (
        <Aviso
          tom={revisao.situacao === 'Aberta' ? 'info' : revisao.situacao === 'Liberada' ? 'ok' : 'erro'}
          texto={
            revisao.situacao === 'Aberta'
              ? `Uma pessoa da nossa equipe vai conferir até ${quando(revisao.decidir_ate)}. A resposta chega por e-mail e aqui.${troca ? '' : ' A Carga não fica reservada.'}`
              : `Uma pessoa da nossa equipe conferiu e ${revisao.situacao === 'Liberada' ? 'liberou' : 'manteve o bloqueio'}: ${revisao.resposta}`
          }
        />
      ) : (
        <>
          <Texto apoio>Quem fez esta conta foi o app. Se ela está errada, peça para uma pessoa conferir.</Texto>
          <Campo e={botoes} rotulo="O que a conta não viu? (opcional)" valor={pedido} mudar={setPedido} linhas maxLength={500} />
          <Botao e={botoes} secundario texto="Pedir revisão" acao={pedir} ocupado={ocupado} />
        </>
      )}
      <Aviso texto={erro} />
    </View>
  );
}

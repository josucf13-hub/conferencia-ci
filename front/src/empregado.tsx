// Quem a Transportadora marcou como empregado não fecha Frete com ela (#112): o motivo e a revisão por uma pessoa.
import { useState } from 'react';
import { View } from 'react-native';

import { chamar } from './api';
import { Botao, Campo, useAcao } from './componentes';
import { quando, type Empregado } from './frete';
import { Aviso, botoes, e } from './pecas';

export function DoEmpregado({ carga, empregado, mudou }: { carga: string; empregado: Empregado; mudou: () => Promise<unknown> }) {
  const [pedido, setPedido] = useState('');
  const { erro, ocupado, agir } = useAcao();
  const { motivo, pode_pedir, revisao } = empregado;
  const pedir = () => agir(async () => { await chamar('rota.frete.empregado.pedir_revisao', { carga, pedido }); await mudou(); });
  return (
    <View style={e.pilha}>
      <Aviso texto={motivo} />
      {!!revisao && (
        <Aviso
          tom={revisao.situacao === 'Aberta' ? 'info' : 'erro'}
          texto={
            revisao.situacao === 'Aberta'
              ? `Uma pessoa da nossa equipe vai conferir até ${quando(revisao.decidir_ate)}. A resposta chega por e-mail e aqui.`
              : `Uma pessoa da nossa equipe conferiu e manteve a marca: ${revisao.resposta}`
          }
        />
      )}
      {pode_pedir && !revisao && (
        <>
          <Campo e={botoes} rotulo="Por que a marca está errada? (opcional)" valor={pedido} mudar={setPedido} linhas maxLength={500} />
          <Botao e={botoes} secundario texto="Pedir revisão" acao={pedir} ocupado={ocupado} />
        </>
      )}
      <Aviso texto={erro} />
    </View>
  );
}

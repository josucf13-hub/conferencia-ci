// A conta do trecho feito, do Frete cancelado (#108) ou da Viagem que terminou no caminho (#109). Quem calcula é o servidor.
import { Text, View } from 'react-native';

import { Resumo } from './componentes';
import { real } from './frete';
import { e, Texto } from './pecas';

export type Conta = { estado: 'A fazer' | 'Sem local'; volta?: undefined } | {
  estado: 'Feita'; ate_onde: string; km: number; km_total: number; valor_do_frete: number; valor_do_trecho: number; piso_do_trecho: number; valor_devido: number;
  volta?: { destino: string; km: number; valor: number; novo_destino: boolean } | null; // só do Frete que a Empresa cancelou na estrada
};

const km = (n: number) => `${n.toLocaleString('pt-BR')} km`;

export function Trecho({ conta, comVolta }: { conta: Conta; comVolta?: boolean }) {
  const { volta } = conta;
  return (
    <View style={{ width: '100%', gap: 8 }}>
      <Text role="heading" aria-level={3} style={e.forte}>Trecho feito</Text>
      {conta.estado === 'A fazer' && <Texto apoio>O app ainda não sabe até onde o caminhão foi. A conta sai quando o MDF-e for encerrado no município onde ele parou.</Texto>}
      {conta.estado === 'Sem local' && <Texto apoio>O app não sabe até onde o caminhão foi. Combinem entre vocês o valor do trecho.</Texto>}
      {conta.estado === 'Feita' && (
        <>
          <Resumo e={e} rotulo="Rodado" valor={`${km(conta.km)} de ${km(conta.km_total)}, até ${conta.ate_onde}`} />
          <Resumo e={e} rotulo="Parte do valor do Frete" valor={`${real(conta.valor_do_frete)} pelos km rodados: ${real(conta.valor_do_trecho)}`} />
          {!!conta.piso_do_trecho && <Resumo e={e} rotulo="Piso da ANTT dos km rodados" valor={real(conta.piso_do_trecho)} />}
          <Resumo e={e} rotulo="Valor devido" valor={real(conta.valor_devido)} />
          {!!conta.piso_do_trecho && <Texto apoio>Vale o maior dos dois, sem passar do valor do Frete.</Texto>}
        </>
      )}
      {volta ? (
        <>
          <Resumo e={e} rotulo={volta.novo_destino ? 'Novo destino' : 'Volta'} valor={`${km(volta.km)} até ${volta.destino}: ${real(volta.valor)}`} />
          <Texto apoio>A Empresa cancelou com a mercadoria na estrada, e por isso paga também este trecho, por fora do valor do Frete.</Texto>
        </>
      ) : comVolta && <Texto apoio>Como a Empresa cancelou com a mercadoria na estrada, ela paga também a volta ou o novo destino.</Texto>}
    </View>
  );
}

// A conta do trecho feito, do Frete cancelado (#108) ou da Viagem que terminou no caminho (#109). Quem calcula é o servidor.
import { Text, View } from 'react-native';

import { Resumo } from './componentes';
import { real } from './frete';
import { e, Placa, Texto } from './pecas';

/** O caminhão que não tinha saído com a carga: a ida rodada até a coleta e a volta, por km do piso. */
export type ContaDoVazio = { estado: 'Feita'; vazio: true; volta?: undefined; km: number; ate_onde?: string | null; saiu_de?: string | null; valor_dos_km: number; parte_fixa: number; valor_devido: number; valor_do_frete: number };

export type Conta = { estado: 'A fazer' | 'Sem local'; vazio?: boolean; falta_a_cidade?: boolean; volta?: undefined } | ContaDoVazio | {
  vazio?: undefined;
  estado: 'Feita'; ate_onde: string | null; km: number; km_total: number; valor_do_frete: number; valor_do_trecho: number; piso_do_trecho: number; valor_devido: number;
  volta?: { destino: string; km: number; valor: number; novo_destino: boolean } | null; // só do Frete que a Empresa cancelou na estrada
};

/** Antes de cancelar: a conta de agora e, sem saber onde o caminhão está, quanto custa cada km da volta ou do novo destino. */
export type Previa = { conta?: Conta | null; por_km: number | null };

const km = (n: number) => `${n.toLocaleString('pt-BR')} km`;

const IDA_E_VOLTA = 'A Empresa paga a ida rodada até a coleta e a volta, pelo valor por km do piso da ANTT, até o valor do Frete.';

function LinhasDoVazio({ conta }: { conta: Conta }) {
  if (conta.estado !== 'Feita' || !conta.vazio) {
    return <Texto apoio>{`${IDA_E_VOLTA} ${conta.estado === 'Sem local' ? 'O app não sabe de onde o caminhão saiu ou onde ele estava. Combinem entre vocês os km.' : conta.estado === 'A fazer' && conta.falta_a_cidade ? 'Falta quem leva a carga dizer em que cidade o caminhão estava.' : 'O app ainda está fazendo a conta.'}`}</Texto>;
  }
  return (
    <>
      <Resumo e={e} rotulo="Ida e volta" valor={`${km(conta.km)} de ida e ${km(conta.km)} de volta: ${real(conta.valor_dos_km)}`} />
      {conta.parte_fixa > 0 && <Resumo e={e} rotulo="Carga e descarga, do piso da ANTT" valor={real(conta.parte_fixa)} />}
      <Resumo e={e} rotulo="A Empresa paga" valor={`${conta.ate_onde ? '' : 'até '}${real(conta.valor_devido)}`} />
      {conta.valor_devido < conta.valor_dos_km + conta.parte_fixa && <Texto apoio>A Empresa paga menos que a soma porque há um limite: o valor do Frete, o que ela viu ao cancelar ou a decisão de um recurso.</Texto>}
      {!conta.ate_onde && <Texto apoio>Este é o máximo: o valor final depende de onde o caminhão estava e só passa disto se a plataforma decidir um recurso.</Texto>}
      {!!conta.saiu_de && <Texto apoio>{`Saiu de ${conta.saiu_de}, pelo que quem dirige informou.`}</Texto>}
      {!!conta.ate_onde && conta.ate_onde !== 'a coleta' && <Texto apoio>{`Estava em ${conta.ate_onde}, pelo que quem leva a carga informou.`}</Texto>}
      <Texto apoio>A Estadia soma por fora. O pedágio não entra nesta conta.</Texto>
    </>
  );
}

export function Trecho({ conta, comVolta }: { conta: Conta; comVolta?: boolean }) {
  if (conta.vazio) {
    return (
      <View style={{ width: '100%', gap: 8 }}>
        <Text role="heading" aria-level={3} style={e.forte}>Ida até a coleta e volta</Text>
        <LinhasDoVazio conta={conta} />
      </View>
    );
  }
  const { volta } = conta;
  return (
    <View style={{ width: '100%', gap: 8 }}>
      <Text role="heading" aria-level={3} style={e.forte}>Trecho feito</Text>
      {conta.estado === 'A fazer' && <Texto apoio>O app ainda não sabe até onde o caminhão foi. A conta sai quando o MDF-e for encerrado no município onde ele parou.</Texto>}
      {conta.estado === 'Sem local' && <Texto apoio>O app não tem como fazer esta conta. Combinem entre vocês o valor do trecho.</Texto>}
      {conta.estado === 'Feita' && (
        <>
          {conta.ate_onde == null && <Texto apoio>O app não sabe até onde o caminhão foi: o valor devido é o que a plataforma decidiu no recurso.</Texto>}
          {conta.ate_onde != null && <Resumo e={e} rotulo="Rodado" valor={`${km(conta.km)} de ${km(conta.km_total)}, até ${conta.ate_onde}`} />}
          {conta.ate_onde != null && <Resumo e={e} rotulo="Parte do valor do Frete" valor={`${real(conta.valor_do_frete)} pelos km rodados: ${real(conta.valor_do_trecho)}`} />}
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

export function ContaDaVolta({ previa: { conta, por_km } }: { previa: Previa }) {
  if (por_km === null && conta && !conta.vazio) {
    return (
      <Placa titulo="Se você cancelar agora">
        <Texto>O caminhão está há mais de 24 horas parado em outra coleta, já com parte da carga. O app não faz esta conta: combinem o valor entre vocês.</Texto>
      </Placa>
    );
  }
  if (por_km === null) {
    return (
      <Placa titulo="Se você cancelar agora">
        {conta ? <LinhasDoVazio conta={conta} /> : <Texto>{`${IDA_E_VOLTA} O app não conseguiu fazer a conta agora.`}</Texto>}
      </Placa>
    );
  }
  if (conta?.estado !== 'Feita' || !conta.volta) {
    return (
      <Placa titulo="Se você cancelar agora">
        <Texto>{`O app ainda não sabe onde o caminhão está. A Empresa paga a parte do Frete pelos km rodados e mais ${real(por_km)} por km até onde a mercadoria for.`}</Texto>
      </Placa>
    );
  }
  const { volta } = conta;
  return (
    <Placa titulo="Se você cancelar agora">
      <Resumo e={e} rotulo="Trecho feito" valor={`${km(conta.km)}, até ${conta.ate_onde}: ${real(conta.valor_devido)}`} />
      <Resumo e={e} rotulo={volta.novo_destino ? 'Novo destino' : 'Volta'} valor={`${km(volta.km)} até ${volta.destino}: ${real(volta.valor)}`} />
      <Resumo e={e} rotulo="A Empresa paga" valor={real(conta.valor_devido + volta.valor)} />
      <Texto apoio>A conta final usa o lugar em que o caminhão parar. Estadia e pedágio deste caminho são por fora.</Texto>
    </Placa>
  );
}

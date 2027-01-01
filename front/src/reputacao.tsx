// A Reputação de um Contratado ou de uma Empresa (#120). Só informa: nada na tela muda por causa dela.
import { View } from 'react-native';

import { Resumo } from './componentes';
import type { Reputacao } from './frete';
import { botoes, Dados, Placa, Texto, Valor } from './pecas';

const nota = (n: number) => n.toLocaleString('pt-BR', { minimumFractionDigits: 1 });
const vezes = (n: number, um: string, varios: string) => `${n} ${n === 1 ? um : varios}`;
const deQue = (r: Reputacao) => (r.lado === 'Contratante' ? 'Reputação como quem contrata' : 'Reputação como quem leva a Carga');
const semMedia = (r: Reputacao) => `Ainda sem avaliações suficientes. A média aparece a partir de ${r.minimo}.`;

/** A de outra pessoa, antes de fechar: em duas linhas, dentro da placa de quem chama. */
export function DaReputacao({ r }: { r: Reputacao }) {
  const media =
    r.media === null
      ? semMedia(r)
      : `${nota(r.media)} de 5, em ${r.avaliacoes} avaliações. ${Object.entries(r.criterios!).map(([c, n]) => `${c}: ${nota(n)}`).join('. ')}.`;
  return (
    <>
      <Resumo e={botoes} rotulo={deQue(r)} valor={media} />
      <Resumo
        e={botoes}
        rotulo="Histórico no app"
        valor={`${vezes(r.concluidos, 'Frete concluído', 'Fretes concluídos')} e ${vezes(r.cancelamentos, 'cancelamento com culpa', 'cancelamentos com culpa')}.`}
      />
    </>
  );
}

/** A de quem está logado (#127): a média é a maior coisa da tela. O servidor manda só as avaliações que já entraram na média, e não quantas faltam. */
export function MinhaMedia({ r }: { r: Reputacao }) {
  const frase = r.media === null ? semMedia(r) : `Média de ${r.avaliacoes} avaliações.`;
  return (
    <View role="group" aria-label={deQue(r)} style={{ gap: 12 }}>
      <Placa viva titulo={deQue(r)} fala={`${deQue(r)}. ${r.media === null ? '' : `${nota(r.media)} de 5. `}${frase}`}>
        {r.media !== null && <Valor viva>{`${nota(r.media)} de 5`}</Valor>}
        <Texto viva>{frase}</Texto>
      </Placa>
      <Placa>
        <Dados
          linhas={[
            ...Object.entries(r.criterios ?? {}).map(([c, n]) => [c, nota(n)] as [string, string]),
            ['Fretes concluídos no app', String(r.concluidos)], ['Cancelamentos com culpa', String(r.cancelamentos)],
          ]}
        />
      </Placa>
    </View>
  );
}

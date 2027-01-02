// Como a Empresa pagou os Fretes, antes do aceite (#104). Só números. API: rota.frete.pagamento.historico.
import { useEffect, useState } from 'react';

import { chamar } from './api';
import { Resumo } from './componentes';
import { e } from './pecas';

type Historico = { minimo: number; suficiente: boolean; fretes?: number; sem_atraso?: number; com_atraso?: number; divida?: number };

export function HistoricoDaEmpresa({ carga }: { carga: string }) {
  const [h, setH] = useState<Historico>();
  useEffect(() => {
    chamar(`rota.frete.pagamento.historico?carga=${encodeURIComponent(carga)}`).then(setH, () => {}); // sem ele, a pessoa ainda fecha o Frete
  }, [carga]);
  if (h?.suficiente === undefined) return null;
  const texto = h.suficiente
    ? `Em ${h.fretes} Fretes com o pagamento informado: ${h.sem_atraso} sem atraso, ${h.com_atraso} com atraso e ${h.divida} com dívida confirmada pela plataforma.`
    : `Ainda não há Fretes suficientes para mostrar. O histórico aparece a partir de ${h.minimo}.`;
  return <Resumo e={e} rotulo="Como esta Empresa paga" valor={texto} />;
}

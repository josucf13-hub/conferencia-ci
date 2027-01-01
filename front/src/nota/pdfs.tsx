// Os PDFs da Nota autorizada: baixar o DACTE e o DAMDFE e, na Empresa, mandar os dois ao motorista da frota (#87).
import { useState } from 'react';
import { Text } from 'react-native';

import { chamar } from '../api';
import { abrir, compartilhar, verPdf } from '../compartilhar';
import { Botao } from '../componentes';
import { API, PDF, urlDe, useEstilos, type Agir, type Nota } from './comum';

// O PDF vai pelo fetch, que o service worker guarda para abrir sem sinal (#67); o Linking navega para fora do
// escopo /emissor/ e o service worker não vê. O XML não fica guardado,
// e vai pelo mesmo caminho: aberto direto, a sessão que acabou aparecia como uma página de erro do servidor.
export function baixar(agir: Agir, nota: string, tipo: string, formato?: 'xml', chave?: string) {
  const url = urlDe(nota, tipo, formato, chave);
  if (formato) return agir(async () => void (await compartilhar(url, `${tipo.replace('-', '')}-${chave ?? nota}.xml`, 'application/xml', true)));
  return agir(async () => void (await compartilhar(url, `${PDF[tipo]}-${nota}.pdf`, 'application/pdf')));
}

/** No visualizador do celular, também sem sinal: só no app instalado. */
export const mostrar = (agir: Agir, nota: string, tipo: string, chave?: string) =>
  agir(async () => void (await verPdf(urlDe(nota, tipo, undefined, chave), `${PDF[tipo]}-${nota}.pdf`, 'application/pdf')));

export function PdfsDaNota({ nota, agir }: { nota?: Nota; agir: Agir }) {
  const { e } = useEstilos();
  const [enviado, setEnviado] = useState(''); // os PDFs foram ao motorista (#87)
  return (
    <>
      {!nota?.so_estadia && nota?.documentos.some((d) => d.situacao === 'Autorizado' && d.tipo === 'CT-e') ? (
        <Text style={e.texto}>Com o MDF-e emitido, o DACTE pode ser mostrado no celular. Se o tomador pedir impresso, imprima e mande com a carga (Ajuste SINIEF 09/07, cláusula 11ª-A).</Text>
      ) : null}
      {nota?.motorista && nota.documentos.some((d) => d.situacao === 'Autorizado')
        ? (['E-mail', 'WhatsApp'] as const).map((canal) => {
            const nomeDoCanal = canal === 'E-mail' ? 'e-mail' : 'WhatsApp';
            return (
              <Botao key={canal} e={e} secundario texto={`Enviar ao motorista por ${nomeDoCanal}`}
                acao={() => agir(async () => {
                  setEnviado('');
                  await chamar(`${API}.enviar_ao_motorista`, { nota: nota.name, canal });
                  setEnviado(`Os documentos foram para o motorista por ${nomeDoCanal}.`);
                })} />
            );
          })
        : null}
      {enviado ? <Text role="status" style={e.texto}>{enviado}</Text> : null}
    </>
  );
}

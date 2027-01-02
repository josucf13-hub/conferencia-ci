// O atendimento, à vista antes e depois de entrar (Lei DF 6.481/2020, art. 1º), e quem é a empresa (Lei DF 4.660/2011, art. 1º).
// Os dados são os de Operadora do App e vêm no index.html (rota/web.py), como a marca: aparecem também sem sinal.
import { Text } from 'react-native';

import { comQuebra, LinhaLink, Placa } from './pecas';
import { LinkLegal } from './termos';
import { cor, letra } from './tema';

type Contato = { email: string; telefone: string; ligar: string; empresa: string };
const contatoDaPagina = () => (globalThis as { rota?: { suporte?: Contato | null } }).rota?.suporte;

export function Suporte({ titulo }: { titulo: string }) {
  const contato = contatoDaPagina();
  return (
    <Placa titulo={titulo}>
      {contato ? (
        <>
          {/* Sem ícone: o endereço inteiro cabe na linha. Links de verdade: dentro de botão, o Safari não deixa selecionar nem copiar o endereço. */}
          <LinhaLink titulo="Mandar um e-mail" sub={<>{comQuebra(contato.email)}{'\nA qualquer hora. Respondemos em até 5 dias corridos.'}</>} href={`mailto:${contato.email}`} />
          <LinhaLink titulo="Telefone (SAC)" sub={`${contato.telefone}\nDe segunda a sexta, das 10h às 18h, no horário de Brasília, menos nos feriados nacionais.`} href={`tel:${contato.ligar}`} />
        </>
      ) : (
        <LinkLegal endereco="termos" texto="Ver o e-mail e o telefone do suporte" />
      )}
    </Placa>
  );
}

/** Razão social, CNPJ, endereço e atendimento no pé da tela. A lei pede letra de pelo menos um quarto da maior da página. */
export function QuemSomos() {
  const empresa = contatoDaPagina()?.empresa;
  return empresa ? <Text style={{ width: '100%', marginTop: 24, fontFamily: letra.texto, fontSize: 14, lineHeight: 20, color: cor.tinta2, textAlign: 'center' }}>{comQuebra(empresa)}</Text> : null;
}

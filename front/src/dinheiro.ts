// O número que a pessoa digita ou cola, em português: "1.500" é mil e quinhentos, e "1.500,50" tem os centavos.

/** Do campo para o servidor. O ponto só é de milhar em grupos de três: "1500.50" continua mil e quinhentos e cinquenta centavos. */
export const dinheiro = (v: string) => {
  const t = v.replace(/r\$|kg|\s/gi, ''); // colado de outro lugar: "R$ 4.500,00", "12 000 kg"
  if (t.includes('.') && t.includes(',')) { // com os dois sinais, o último é o dos centavos
    return t.lastIndexOf(',') > t.lastIndexOf('.') ? t.replace(/\./g, '').replace(',', '.') : t.replace(/,/g, '');
  }
  return /^[1-9]\d{0,2}(\.\d{3})+$/.test(t) ? t.replace(/\./g, '') : t.replace(',', '.');
};

/** O mesmo, como número; o que não é número vale 0, e a Nota acusa a falta. */
export const emNumero = (v?: string | number | null) => (typeof v === 'number' ? v : Number(dinheiro(v ?? '')) || 0);

/** Do servidor para o campo, com a vírgula: sem isso, 12.345 kg com três casas voltaria como doze mil. */
export const noCampo = (v: unknown) => String(v ?? '').replace('.', ',');

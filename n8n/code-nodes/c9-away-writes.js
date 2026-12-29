// [C9] Away Writes: one item per Away row to write (a new proposal or an extension).
return (c9First('Report').away || []).map(w => ({ json: w }));

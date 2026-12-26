//! Slice 4A zero-dependency fuel-metered WebAssembly MVP Cartridge VM for Psycursis
//! (`PSY_ABI_VERSION == 800`).
//!
//! Security & resource invariants:
//! - Max binary size: `1 MiB` (`1_048_576` bytes)
//! - Max linear memory: `256` pages (`16 MiB`, `65_536` bytes/page)
//! - Max stack/call/control depth: `256`
//! - Hard fuel cap: `5_000_000` instructions
//! - Zero WASI FS/Net: rejects ANY import whose module name is not `"psy"`
//! - Canonical NaN normalization on all `f32`/`f64` constants, arithmetic, loads, and stores
//! - SHA-256 attestation digest via `crate::platform_ext::sha256_bytes_safe`

use crate::platform_ext::{ranges_disjoint, sha256_bytes_safe, slice_from_raw, slice_from_raw_mut};

pub const WASM_MAX_BINARY_BYTES: usize = 1_048_576;
pub const WASM_MAX_MEMORY_PAGES: u32 = 256;
pub const WASM_PAGE_BYTES: usize = 65_536;
pub const WASM_MAX_STACK_DEPTH: usize = 256;
pub const WASM_DEFAULT_FUEL: u64 = 5_000_000;
pub const WASM_MAX_LOCALS_PER_FUNC: usize = 65_536;

pub const WASM_CANON_NAN_F32: u32 = 0x7fc0_0000;
pub const WASM_CANON_NAN_F64: u64 = 0x7ff8_0000_0000_0000;

/// C-ABI return codes.
pub const WASM_OK: i32 = 0;
pub const WASM_ERR_INVALID_ARGS: i32 = -1;
pub const WASM_ERR_VALIDATION: i32 = -2;
pub const WASM_ERR_REJECTED_IMPORT: i32 = -3;
pub const WASM_ERR_FUEL_EXHAUSTED: i32 = -4;
pub const WASM_ERR_MEMORY_OOB: i32 = -5;
pub const WASM_ERR_STACK_OVERFLOW: i32 = -6;
pub const WASM_ERR_TRAP: i32 = -7;
pub const WASM_ERR_EXPORT_NOT_FOUND: i32 = -8;

#[inline]
pub fn canon_f32_bits(bits: u32) -> u32 {
    if f32::from_bits(bits).is_nan() {
        WASM_CANON_NAN_F32
    } else {
        bits
    }
}

#[inline]
pub fn canon_f64_bits(bits: u64) -> u64 {
    if f64::from_bits(bits).is_nan() {
        WASM_CANON_NAN_F64
    } else {
        bits
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WasmError {
    InvalidArgs,
    Validation,
    RejectedImport,
    FuelExhausted,
    MemoryOob,
    StackOverflow,
    Trap,
    ExportNotFound,
}

impl WasmError {
    pub fn code(self) -> i32 {
        match self {
            WasmError::InvalidArgs => WASM_ERR_INVALID_ARGS,
            WasmError::Validation => WASM_ERR_VALIDATION,
            WasmError::RejectedImport => WASM_ERR_REJECTED_IMPORT,
            WasmError::FuelExhausted => WASM_ERR_FUEL_EXHAUSTED,
            WasmError::MemoryOob => WASM_ERR_MEMORY_OOB,
            WasmError::StackOverflow => WASM_ERR_STACK_OVERFLOW,
            WasmError::Trap => WASM_ERR_TRAP,
            WasmError::ExportNotFound => WASM_ERR_EXPORT_NOT_FOUND,
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ValType {
    I32,
    I64,
    F32,
    F64,
}

impl ValType {
    #[inline]
    fn default_val(self) -> WasmVal {
        match self {
            ValType::I32 => WasmVal::I32(0),
            ValType::I64 => WasmVal::I64(0),
            ValType::F32 => WasmVal::F32(0),
            ValType::F64 => WasmVal::F64(0),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum WasmVal {
    I32(i32),
    I64(i64),
    F32(u32),
    F64(u64),
}

impl WasmVal {
    pub fn as_i64(self) -> i64 {
        match self {
            WasmVal::I32(v) => v as i64,
            WasmVal::I64(v) => v,
            WasmVal::F32(bits) => canon_f32_bits(bits) as i64,
            WasmVal::F64(bits) => canon_f64_bits(bits) as i64,
        }
    }

    #[inline]
    fn matches(self, ty: ValType) -> bool {
        matches!(
            (self, ty),
            (WasmVal::I32(_), ValType::I32)
                | (WasmVal::I64(_), ValType::I64)
                | (WasmVal::F32(_), ValType::F32)
                | (WasmVal::F64(_), ValType::F64)
        )
    }

    #[inline]
    fn as_i32(self) -> Result<i32, WasmError> {
        match self {
            WasmVal::I32(v) => Ok(v),
            _ => Err(WasmError::Trap),
        }
    }

    #[inline]
    fn as_i64_strict(self) -> Result<i64, WasmError> {
        match self {
            WasmVal::I64(v) => Ok(v),
            _ => Err(WasmError::Trap),
        }
    }

    #[inline]
    fn as_f32(self) -> Result<f32, WasmError> {
        match self {
            WasmVal::F32(b) => Ok(f32::from_bits(canon_f32_bits(b))),
            _ => Err(WasmError::Trap),
        }
    }

    #[inline]
    fn as_f64(self) -> Result<f64, WasmError> {
        match self {
            WasmVal::F64(b) => Ok(f64::from_bits(canon_f64_bits(b))),
            _ => Err(WasmError::Trap),
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PsyHostImport {
    FrameInfo,
    FrameCopyRgba,
    DispatchEvent,
    GroundBox,
    RelaySend,
    LogTrace,
}

impl PsyHostImport {
    fn from_name(name: &str) -> Option<Self> {
        match name {
            "frame_info" => Some(Self::FrameInfo),
            "frame_copy_rgba" => Some(Self::FrameCopyRgba),
            "dispatch_event" => Some(Self::DispatchEvent),
            "ground_box" => Some(Self::GroundBox),
            "relay_send" => Some(Self::RelaySend),
            "log_trace" => Some(Self::LogTrace),
            _ => None,
        }
    }
}

/// Host callback interface for `"psy"` imports inside safe Rust execution.
pub trait WasmHost {
    fn call(
        &mut self,
        import: PsyHostImport,
        args: &[WasmVal],
        result_types: &[ValType],
        memory: &mut [u8],
    ) -> Result<Vec<WasmVal>, WasmError>;
}

/// Default pure C-ABI host that counts `"psy"` host calls and returns deterministic zero values.
#[derive(Clone, Copy, Debug, Default)]
pub struct NullPsyHost {
    pub host_calls: u32,
}

impl WasmHost for NullPsyHost {
    fn call(
        &mut self,
        _import: PsyHostImport,
        _args: &[WasmVal],
        result_types: &[ValType],
        _memory: &mut [u8],
    ) -> Result<Vec<WasmVal>, WasmError> {
        self.host_calls = self.host_calls.saturating_add(1);
        Ok(result_types.iter().map(|t| t.default_val()).collect())
    }
}

#[derive(Clone, Debug)]
struct FuncType {
    params: Vec<ValType>,
    results: Vec<ValType>,
}

#[derive(Clone, Copy, Debug)]
struct BlockMeta {
    arity: usize,
    else_pc: Option<usize>,
    end_pc: usize,
}

#[derive(Clone, Copy, Debug)]
enum Instr {
    Unreachable,
    Nop,
    Block(BlockMeta),
    Loop(BlockMeta),
    If(BlockMeta),
    Else(usize), // target end_pc
    End,
    Br(u32),
    BrIf(u32),
    Return,
    Call(u32),
    Drop,
    Select,
    LocalGet(u32),
    LocalSet(u32),
    LocalTee(u32),
    GlobalGet(u32),
    GlobalSet(u32),
    I32Load(u32),
    I64Load(u32),
    F32Load(u32),
    F64Load(u32),
    I32Store(u32),
    I64Store(u32),
    F32Store(u32),
    F64Store(u32),
    MemorySize,
    MemoryGrow,
    I32Const(i32),
    I64Const(i64),
    F32Const(u32),
    F64Const(u64),
    I32Eqz,
    I32Eq,
    I32Ne,
    I32LtS,
    I32LtU,
    I32GtS,
    I32GtU,
    I32LeS,
    I32LeU,
    I32GeS,
    I32GeU,
    I64Eqz,
    I64Eq,
    I64Ne,
    I64LtS,
    I64LtU,
    I64GtS,
    I64GtU,
    I64LeS,
    I64LeU,
    I64GeS,
    I64GeU,
    F32Eq,
    F32Ne,
    F32Lt,
    F32Gt,
    F32Le,
    F32Ge,
    F64Eq,
    F64Ne,
    F64Lt,
    F64Gt,
    F64Le,
    F64Ge,
    I32Add,
    I32Sub,
    I32Mul,
    I32DivS,
    I32DivU,
    I32RemS,
    I32RemU,
    I32And,
    I32Or,
    I32Xor,
    I32Shl,
    I32ShrS,
    I32ShrU,
    I64Add,
    I64Sub,
    I64Mul,
    I64DivS,
    I64DivU,
    I64RemS,
    I64RemU,
    I64And,
    I64Or,
    I64Xor,
    I64Shl,
    I64ShrS,
    I64ShrU,
    F32Abs,
    F32Neg,
    F32Sqrt,
    F32Add,
    F32Sub,
    F32Mul,
    F32Div,
    F64Abs,
    F64Neg,
    F64Sqrt,
    F64Add,
    F64Sub,
    F64Mul,
    F64Div,
    I32WrapI64,
    I64ExtendI32S,
    I64ExtendI32U,
}

#[derive(Clone, Debug)]
struct ImportedFunc {
    type_idx: u32,
    kind: PsyHostImport,
}

#[derive(Clone, Debug)]
struct GlobalDef {
    val_type: ValType,
    mutable: bool,
    init: WasmVal,
}

#[derive(Clone, Debug)]
struct FuncBody {
    type_idx: u32,
    locals: Vec<ValType>,
    code: Vec<Instr>,
}

#[derive(Clone, Debug)]
struct DataSeg {
    offset: u32,
    bytes: Vec<u8>,
}

#[derive(Clone, Debug)]
struct MemoryDef {
    min_pages: u32,
    max_pages: u32,
}

/// Validated, pre-decoded WebAssembly MVP module.
#[derive(Clone, Debug)]
pub struct WasmModule {
    pub sha256: [u8; 32],
    types: Vec<FuncType>,
    imports: Vec<ImportedFunc>,
    funcs: Vec<FuncBody>,
    memory: Option<MemoryDef>,
    globals: Vec<GlobalDef>,
    func_exports: Vec<(String, u32)>,
    data: Vec<DataSeg>,
}

struct Reader<'a> {
    data: &'a [u8],
    pos: usize,
}

impl<'a> Reader<'a> {
    fn new(data: &'a [u8]) -> Self {
        Self { data, pos: 0 }
    }

    fn remaining(&self) -> usize {
        self.data.len().saturating_sub(self.pos)
    }

    fn read_u8(&mut self) -> Result<u8, WasmError> {
        let b = *self.data.get(self.pos).ok_or(WasmError::Validation)?;
        self.pos += 1;
        Ok(b)
    }

    fn read_bytes(&mut self, len: usize) -> Result<&'a [u8], WasmError> {
        let end = self.pos.checked_add(len).ok_or(WasmError::Validation)?;
        let slice = self.data.get(self.pos..end).ok_or(WasmError::Validation)?;
        self.pos = end;
        Ok(slice)
    }

    fn read_u32_leb(&mut self) -> Result<u32, WasmError> {
        let mut result = 0u32;
        let mut shift = 0u32;
        for i in 0..5 {
            let byte = self.read_u8()?;
            if i == 4 && (byte & 0xF0) != 0 {
                return Err(WasmError::Validation);
            }
            result |= ((byte & 0x7F) as u32) << shift;
            if (byte & 0x80) == 0 {
                return Ok(result);
            }
            shift += 7;
        }
        Err(WasmError::Validation)
    }

    fn read_i32_leb(&mut self) -> Result<i32, WasmError> {
        let mut result = 0i32;
        let mut shift = 0u32;
        for i in 0..5 {
            let byte = self.read_u8()?;
            if i == 4 {
                let top = byte & 0x78;
                if (byte & 0x80) != 0 || (top != 0x00 && top != 0x78) {
                    return Err(WasmError::Validation);
                }
            }
            result |= ((byte & 0x7F) as i32) << shift;
            shift += 7;
            if (byte & 0x80) == 0 {
                if shift < 32 && (byte & 0x40) != 0 {
                    result |= !0i32 << shift;
                }
                return Ok(result);
            }
        }
        Err(WasmError::Validation)
    }

    fn read_i64_leb(&mut self) -> Result<i64, WasmError> {
        let mut result = 0i64;
        let mut shift = 0u32;
        for i in 0..10 {
            let byte = self.read_u8()?;
            if i == 9 {
                let top = byte & 0x7E;
                if (byte & 0x80) != 0 || (top != 0x00 && top != 0x7E) {
                    return Err(WasmError::Validation);
                }
            }
            result |= ((byte & 0x7F) as i64) << shift;
            shift += 7;
            if (byte & 0x80) == 0 {
                if shift < 64 && (byte & 0x40) != 0 {
                    result |= !0i64 << shift;
                }
                return Ok(result);
            }
        }
        Err(WasmError::Validation)
    }

    fn read_f32_bits(&mut self) -> Result<u32, WasmError> {
        let b = self.read_bytes(4)?;
        Ok(canon_f32_bits(u32::from_le_bytes([b[0], b[1], b[2], b[3]])))
    }

    fn read_f64_bits(&mut self) -> Result<u64, WasmError> {
        let b = self.read_bytes(8)?;
        Ok(canon_f64_bits(u64::from_le_bytes([
            b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7],
        ])))
    }

    fn read_name(&mut self) -> Result<String, WasmError> {
        let len = self.read_u32_leb()? as usize;
        let bytes = self.read_bytes(len)?;
        std::str::from_utf8(bytes)
            .map(|s| s.to_owned())
            .map_err(|_| WasmError::Validation)
    }

    fn read_valtype(&mut self) -> Result<ValType, WasmError> {
        match self.read_u8()? {
            0x7F => Ok(ValType::I32),
            0x7E => Ok(ValType::I64),
            0x7D => Ok(ValType::F32),
            0x7C => Ok(ValType::F64),
            _ => Err(WasmError::Validation),
        }
    }

    fn read_limits(&mut self) -> Result<(u32, Option<u32>), WasmError> {
        match self.read_u8()? {
            0x00 => Ok((self.read_u32_leb()?, None)),
            0x01 => {
                let min = self.read_u32_leb()?;
                let max = self.read_u32_leb()?;
                if min > max {
                    return Err(WasmError::Validation);
                }
                Ok((min, Some(max)))
            }
            _ => Err(WasmError::Validation),
        }
    }

    fn read_block_arity(&mut self, types: &[FuncType]) -> Result<usize, WasmError> {
        let first = *self.data.get(self.pos).ok_or(WasmError::Validation)?;
        match first {
            0x40 => {
                self.pos += 1;
                Ok(0)
            }
            0x7F | 0x7E | 0x7D | 0x7C => {
                self.pos += 1;
                Ok(1)
            }
            _ => {
                let idx = self.read_i64_leb()?;
                if idx < 0 || idx as usize >= types.len() {
                    return Err(WasmError::Validation);
                }
                Ok(types[idx as usize].results.len())
            }
        }
    }

    fn read_memarg(&mut self) -> Result<u32, WasmError> {
        let _align = self.read_u32_leb()?;
        let offset = self.read_u32_leb()?;
        Ok(offset)
    }

    fn read_const_expr(&mut self, globals: &[GlobalDef]) -> Result<WasmVal, WasmError> {
        let op = self.read_u8()?;
        let val = match op {
            0x41 => WasmVal::I32(self.read_i32_leb()?),
            0x42 => WasmVal::I64(self.read_i64_leb()?),
            0x43 => WasmVal::F32(self.read_f32_bits()?),
            0x44 => WasmVal::F64(self.read_f64_bits()?),
            0x23 => {
                let idx = self.read_u32_leb()? as usize;
                globals.get(idx).ok_or(WasmError::Validation)?.init
            }
            _ => return Err(WasmError::Validation),
        };
        if self.read_u8()? != 0x0B {
            return Err(WasmError::Validation);
        }
        Ok(val)
    }
}

fn decode_function_code(r: &mut Reader<'_>, types: &[FuncType]) -> Result<Vec<Instr>, WasmError> {
    #[derive(Clone, Copy)]
    enum OpenKind {
        Block,
        Loop,
        If,
    }
    struct OpenFrame {
        kind: OpenKind,
        open_pc: usize,
        else_pc: Option<usize>,
    }

    let mut code = Vec::new();
    let mut opens: Vec<OpenFrame> = Vec::new();

    loop {
        if r.remaining() == 0 {
            return Err(WasmError::Validation);
        }
        let op = r.read_u8()?;
        match op {
            0x00 => code.push(Instr::Unreachable),
            0x01 => code.push(Instr::Nop),
            0x02 => {
                let arity = r.read_block_arity(types)?;
                let pc = code.len();
                code.push(Instr::Block(BlockMeta {
                    arity,
                    else_pc: None,
                    end_pc: 0,
                }));
                opens.push(OpenFrame {
                    kind: OpenKind::Block,
                    open_pc: pc,
                    else_pc: None,
                });
            }
            0x03 => {
                let arity = r.read_block_arity(types)?;
                let pc = code.len();
                code.push(Instr::Loop(BlockMeta {
                    arity,
                    else_pc: None,
                    end_pc: 0,
                }));
                opens.push(OpenFrame {
                    kind: OpenKind::Loop,
                    open_pc: pc,
                    else_pc: None,
                });
            }
            0x04 => {
                let arity = r.read_block_arity(types)?;
                let pc = code.len();
                code.push(Instr::If(BlockMeta {
                    arity,
                    else_pc: None,
                    end_pc: 0,
                }));
                opens.push(OpenFrame {
                    kind: OpenKind::If,
                    open_pc: pc,
                    else_pc: None,
                });
            }
            0x05 => {
                let top = opens.last_mut().ok_or(WasmError::Validation)?;
                if !matches!(top.kind, OpenKind::If) || top.else_pc.is_some() {
                    return Err(WasmError::Validation);
                }
                let else_pc = code.len();
                top.else_pc = Some(else_pc);
                code.push(Instr::Else(0));
            }
            0x0B => {
                let end_pc = code.len();
                code.push(Instr::End);
                if let Some(frame) = opens.pop() {
                    match &mut code[frame.open_pc] {
                        Instr::Block(m) | Instr::Loop(m) => m.end_pc = end_pc,
                        Instr::If(m) => {
                            m.end_pc = end_pc;
                            m.else_pc = frame.else_pc;
                        }
                        _ => return Err(WasmError::Validation),
                    }
                    if let Some(epc) = frame.else_pc {
                        code[epc] = Instr::Else(end_pc);
                    }
                } else {
                    break;
                }
            }
            0x0C => code.push(Instr::Br(r.read_u32_leb()?)),
            0x0D => code.push(Instr::BrIf(r.read_u32_leb()?)),
            0x0F => code.push(Instr::Return),
            0x10 => code.push(Instr::Call(r.read_u32_leb()?)),
            0x1A => code.push(Instr::Drop),
            0x1B => code.push(Instr::Select),
            0x20 => code.push(Instr::LocalGet(r.read_u32_leb()?)),
            0x21 => code.push(Instr::LocalSet(r.read_u32_leb()?)),
            0x22 => code.push(Instr::LocalTee(r.read_u32_leb()?)),
            0x23 => code.push(Instr::GlobalGet(r.read_u32_leb()?)),
            0x24 => code.push(Instr::GlobalSet(r.read_u32_leb()?)),
            0x28 => code.push(Instr::I32Load(r.read_memarg()?)),
            0x29 => code.push(Instr::I64Load(r.read_memarg()?)),
            0x2A => code.push(Instr::F32Load(r.read_memarg()?)),
            0x2B => code.push(Instr::F64Load(r.read_memarg()?)),
            0x36 => code.push(Instr::I32Store(r.read_memarg()?)),
            0x37 => code.push(Instr::I64Store(r.read_memarg()?)),
            0x38 => code.push(Instr::F32Store(r.read_memarg()?)),
            0x39 => code.push(Instr::F64Store(r.read_memarg()?)),
            0x3F => {
                if r.read_u8()? != 0x00 {
                    return Err(WasmError::Validation);
                }
                code.push(Instr::MemorySize);
            }
            0x40 => {
                if r.read_u8()? != 0x00 {
                    return Err(WasmError::Validation);
                }
                code.push(Instr::MemoryGrow);
            }
            0x41 => code.push(Instr::I32Const(r.read_i32_leb()?)),
            0x42 => code.push(Instr::I64Const(r.read_i64_leb()?)),
            0x43 => code.push(Instr::F32Const(r.read_f32_bits()?)),
            0x44 => code.push(Instr::F64Const(r.read_f64_bits()?)),
            0x45 => code.push(Instr::I32Eqz),
            0x46 => code.push(Instr::I32Eq),
            0x47 => code.push(Instr::I32Ne),
            0x48 => code.push(Instr::I32LtS),
            0x49 => code.push(Instr::I32LtU),
            0x4A => code.push(Instr::I32GtS),
            0x4B => code.push(Instr::I32GtU),
            0x4C => code.push(Instr::I32LeS),
            0x4D => code.push(Instr::I32LeU),
            0x4E => code.push(Instr::I32GeS),
            0x4F => code.push(Instr::I32GeU),
            0x50 => code.push(Instr::I64Eqz),
            0x51 => code.push(Instr::I64Eq),
            0x52 => code.push(Instr::I64Ne),
            0x53 => code.push(Instr::I64LtS),
            0x54 => code.push(Instr::I64LtU),
            0x55 => code.push(Instr::I64GtS),
            0x56 => code.push(Instr::I64GtU),
            0x57 => code.push(Instr::I64LeS),
            0x58 => code.push(Instr::I64LeU),
            0x59 => code.push(Instr::I64GeS),
            0x5A => code.push(Instr::I64GeU),
            0x5B => code.push(Instr::F32Eq),
            0x5C => code.push(Instr::F32Ne),
            0x5D => code.push(Instr::F32Lt),
            0x5E => code.push(Instr::F32Gt),
            0x5F => code.push(Instr::F32Le),
            0x60 => code.push(Instr::F32Ge),
            0x61 => code.push(Instr::F64Eq),
            0x62 => code.push(Instr::F64Ne),
            0x63 => code.push(Instr::F64Lt),
            0x64 => code.push(Instr::F64Gt),
            0x65 => code.push(Instr::F64Le),
            0x66 => code.push(Instr::F64Ge),
            0x6A => code.push(Instr::I32Add),
            0x6B => code.push(Instr::I32Sub),
            0x6C => code.push(Instr::I32Mul),
            0x6D => code.push(Instr::I32DivS),
            0x6E => code.push(Instr::I32DivU),
            0x6F => code.push(Instr::I32RemS),
            0x70 => code.push(Instr::I32RemU),
            0x71 => code.push(Instr::I32And),
            0x72 => code.push(Instr::I32Or),
            0x73 => code.push(Instr::I32Xor),
            0x74 => code.push(Instr::I32Shl),
            0x75 => code.push(Instr::I32ShrS),
            0x76 => code.push(Instr::I32ShrU),
            0x7C => code.push(Instr::I64Add),
            0x7D => code.push(Instr::I64Sub),
            0x7E => code.push(Instr::I64Mul),
            0x7F => code.push(Instr::I64DivS),
            0x80 => code.push(Instr::I64DivU),
            0x81 => code.push(Instr::I64RemS),
            0x82 => code.push(Instr::I64RemU),
            0x83 => code.push(Instr::I64And),
            0x84 => code.push(Instr::I64Or),
            0x85 => code.push(Instr::I64Xor),
            0x86 => code.push(Instr::I64Shl),
            0x87 => code.push(Instr::I64ShrS),
            0x88 => code.push(Instr::I64ShrU),
            0x8B => code.push(Instr::F32Abs),
            0x8C => code.push(Instr::F32Neg),
            0x91 => code.push(Instr::F32Sqrt),
            0x92 => code.push(Instr::F32Add),
            0x93 => code.push(Instr::F32Sub),
            0x94 => code.push(Instr::F32Mul),
            0x95 => code.push(Instr::F32Div),
            0x99 => code.push(Instr::F64Abs),
            0x9A => code.push(Instr::F64Neg),
            0x9F => code.push(Instr::F64Sqrt),
            0xA0 => code.push(Instr::F64Add),
            0xA1 => code.push(Instr::F64Sub),
            0xA2 => code.push(Instr::F64Mul),
            0xA3 => code.push(Instr::F64Div),
            0xA7 => code.push(Instr::I32WrapI64),
            0xAC => code.push(Instr::I64ExtendI32S),
            0xAD => code.push(Instr::I64ExtendI32U),
            _ => return Err(WasmError::Validation),
        }
    }

    Ok(code)
}

impl WasmModule {
    /// Parses and validates a WebAssembly MVP binary with strict resource and import caps.
    pub fn parse(wasm: &[u8]) -> Result<Self, WasmError> {
        if wasm.len() < 8 || wasm.len() > WASM_MAX_BINARY_BYTES {
            return Err(WasmError::Validation);
        }
        if &wasm[0..4] != b"\0asm" || &wasm[4..8] != [1, 0, 0, 0].as_slice() {
            return Err(WasmError::Validation);
        }
        let sha256 = sha256_bytes_safe(wasm);

        let mut types: Vec<FuncType> = Vec::new();
        let mut imports: Vec<ImportedFunc> = Vec::new();
        let mut func_type_indices: Vec<u32> = Vec::new();
        let mut memory: Option<MemoryDef> = None;
        let mut globals: Vec<GlobalDef> = Vec::new();
        let mut func_exports: Vec<(String, u32)> = Vec::new();
        let mut funcs: Vec<FuncBody> = Vec::new();
        let mut data: Vec<DataSeg> = Vec::new();

        let mut r = Reader::new(&wasm[8..]);
        let mut last_sec_id = 0u8;

        while r.remaining() > 0 {
            let sec_id = r.read_u8()?;
            let sec_len = r.read_u32_leb()? as usize;
            let sec_bytes = r.read_bytes(sec_len)?;

            if sec_id != 0 {
                if sec_id <= last_sec_id {
                    return Err(WasmError::Validation);
                }
                last_sec_id = sec_id;
            }

            let mut sr = Reader::new(sec_bytes);
            match sec_id {
                0 => {
                    // Custom section: skip safely.
                }
                1 => {
                    // Type section
                    let count = sr.read_u32_leb()? as usize;
                    types.reserve(count.min(1024));
                    for _ in 0..count {
                        if sr.read_u8()? != 0x60 {
                            return Err(WasmError::Validation);
                        }
                        let pc = sr.read_u32_leb()? as usize;
                        let mut params = Vec::with_capacity(pc.min(64));
                        for _ in 0..pc {
                            params.push(sr.read_valtype()?);
                        }
                        let rc = sr.read_u32_leb()? as usize;
                        let mut results = Vec::with_capacity(rc.min(16));
                        for _ in 0..rc {
                            results.push(sr.read_valtype()?);
                        }
                        types.push(FuncType { params, results });
                    }
                    if sr.remaining() != 0 {
                        return Err(WasmError::Validation);
                    }
                }
                2 => {
                    // Import section: ONLY "psy" host imports are allowed (zero WASI FS/Net).
                    let count = sr.read_u32_leb()? as usize;
                    for _ in 0..count {
                        let module_name = sr.read_name()?;
                        let field_name = sr.read_name()?;
                        let desc = sr.read_u8()?;
                        if module_name != "psy" {
                            return Err(WasmError::RejectedImport);
                        }
                        let Some(kind) = PsyHostImport::from_name(&field_name) else {
                            return Err(WasmError::RejectedImport);
                        };
                        if desc != 0x00 {
                            return Err(WasmError::RejectedImport);
                        }
                        let type_idx = sr.read_u32_leb()?;
                        if type_idx as usize >= types.len() {
                            return Err(WasmError::Validation);
                        }
                        imports.push(ImportedFunc { type_idx, kind });
                    }
                    if sr.remaining() != 0 {
                        return Err(WasmError::Validation);
                    }
                }
                3 => {
                    // Function section
                    let count = sr.read_u32_leb()? as usize;
                    func_type_indices.reserve(count.min(1024));
                    for _ in 0..count {
                        let type_idx = sr.read_u32_leb()?;
                        if type_idx as usize >= types.len() {
                            return Err(WasmError::Validation);
                        }
                        func_type_indices.push(type_idx);
                    }
                    if sr.remaining() != 0 {
                        return Err(WasmError::Validation);
                    }
                }
                5 => {
                    // Memory section
                    let count = sr.read_u32_leb()?;
                    if count > 1 || memory.is_some() {
                        return Err(WasmError::Validation);
                    }
                    if count == 1 {
                        let (min_pages, max_opt) = sr.read_limits()?;
                        if min_pages > WASM_MAX_MEMORY_PAGES {
                            return Err(WasmError::MemoryOob);
                        }
                        let max_pages = max_opt
                            .unwrap_or(WASM_MAX_MEMORY_PAGES)
                            .min(WASM_MAX_MEMORY_PAGES);
                        memory = Some(MemoryDef {
                            min_pages,
                            max_pages,
                        });
                    }
                    if sr.remaining() != 0 {
                        return Err(WasmError::Validation);
                    }
                }
                6 => {
                    // Global section
                    let count = sr.read_u32_leb()? as usize;
                    for _ in 0..count {
                        let val_type = sr.read_valtype()?;
                        let mut_byte = sr.read_u8()?;
                        if mut_byte > 1 {
                            return Err(WasmError::Validation);
                        }
                        let init = sr.read_const_expr(&globals)?;
                        if !init.matches(val_type) {
                            return Err(WasmError::Validation);
                        }
                        globals.push(GlobalDef {
                            val_type,
                            mutable: mut_byte == 1,
                            init,
                        });
                    }
                    if sr.remaining() != 0 {
                        return Err(WasmError::Validation);
                    }
                }
                7 => {
                    // Export section
                    let total_funcs = imports
                        .len()
                        .checked_add(func_type_indices.len())
                        .ok_or(WasmError::Validation)?;
                    let count = sr.read_u32_leb()? as usize;
                    for _ in 0..count {
                        let name = sr.read_name()?;
                        let kind = sr.read_u8()?;
                        let idx = sr.read_u32_leb()?;
                        match kind {
                            0x00 => {
                                if idx as usize >= total_funcs {
                                    return Err(WasmError::Validation);
                                }
                                func_exports.push((name, idx));
                            }
                            0x02 => {
                                if memory.is_none() || idx != 0 {
                                    return Err(WasmError::Validation);
                                }
                            }
                            0x03 => {
                                if idx as usize >= globals.len() {
                                    return Err(WasmError::Validation);
                                }
                            }
                            0x01 => {
                                // Table export unsupported in MVP subset.
                                return Err(WasmError::Validation);
                            }
                            _ => return Err(WasmError::Validation),
                        }
                    }
                    if sr.remaining() != 0 {
                        return Err(WasmError::Validation);
                    }
                }
                10 => {
                    // Code section
                    let count = sr.read_u32_leb()? as usize;
                    if count != func_type_indices.len() {
                        return Err(WasmError::Validation);
                    }
                    funcs.reserve(count);
                    for &type_idx in &func_type_indices {
                        let body_len = sr.read_u32_leb()? as usize;
                        let body_bytes = sr.read_bytes(body_len)?;
                        let mut br = Reader::new(body_bytes);
                        let local_groups = br.read_u32_leb()? as usize;
                        let mut locals = Vec::new();
                        for _ in 0..local_groups {
                            let n = br.read_u32_leb()? as usize;
                            let ty = br.read_valtype()?;
                            if locals
                                .len()
                                .checked_add(n)
                                .map_or(true, |tot| tot > WASM_MAX_LOCALS_PER_FUNC)
                            {
                                return Err(WasmError::Validation);
                            }
                            locals.resize(locals.len() + n, ty);
                        }
                        let code = decode_function_code(&mut br, &types)?;
                        if br.remaining() != 0 {
                            return Err(WasmError::Validation);
                        }
                        funcs.push(FuncBody {
                            type_idx,
                            locals,
                            code,
                        });
                    }
                    if sr.remaining() != 0 {
                        return Err(WasmError::Validation);
                    }
                }
                11 => {
                    // Data section (active segments for memory 0)
                    let mem_bytes = memory
                        .as_ref()
                        .map(|m| (m.min_pages as usize) * WASM_PAGE_BYTES)
                        .ok_or(WasmError::MemoryOob)?;
                    let count = sr.read_u32_leb()? as usize;
                    for _ in 0..count {
                        let mem_idx = sr.read_u32_leb()?;
                        if mem_idx != 0 {
                            return Err(WasmError::Validation);
                        }
                        let offset_val = sr.read_const_expr(&globals)?;
                        let offset = offset_val.as_i32()? as u32;
                        let dlen = sr.read_u32_leb()? as usize;
                        let dbytes = sr.read_bytes(dlen)?;
                        let end = (offset as usize)
                            .checked_add(dlen)
                            .ok_or(WasmError::MemoryOob)?;
                        if end > mem_bytes {
                            return Err(WasmError::MemoryOob);
                        }
                        data.push(DataSeg {
                            offset,
                            bytes: dbytes.to_vec(),
                        });
                    }
                    if sr.remaining() != 0 {
                        return Err(WasmError::Validation);
                    }
                }
                _ => return Err(WasmError::Validation),
            }
        }

        if funcs.len() != func_type_indices.len() {
            return Err(WasmError::Validation);
        }

        Ok(Self {
            sha256,
            types,
            imports,
            funcs,
            memory,
            globals,
            func_exports,
            data,
        })
    }
}

/// Execution summary returned by `WasmCartridgeVm::run`.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct WasmRunOutcome {
    pub results: Vec<WasmVal>,
    pub fuel_used: u64,
    pub sha256: [u8; 32],
}

/// Stateful fuel-metered WebAssembly MVP interpreter.
pub struct WasmCartridgeVm {
    module: WasmModule,
    memory: Vec<u8>,
    max_pages: u32,
    globals: Vec<WasmVal>,
    fuel_limit: u64,
    fuel_remaining: u64,
}

#[derive(Clone, Copy)]
enum CtrlKind {
    Func,
    Block,
    Loop,
    If,
}

#[derive(Clone, Copy)]
struct CtrlFrame {
    kind: CtrlKind,
    start_pc: usize,
    end_pc: usize,
    stack_height: usize,
    arity: usize,
}

struct CallFrame {
    func_idx: usize,
    pc: usize,
    locals: Vec<WasmVal>,
    ctrl: Vec<CtrlFrame>,
}

impl WasmCartridgeVm {
    pub fn from_bytes(wasm: &[u8], fuel_limit: u64) -> Result<Self, WasmError> {
        let module = WasmModule::parse(wasm)?;
        Self::from_module(module, fuel_limit)
    }

    pub fn from_module(module: WasmModule, fuel_limit: u64) -> Result<Self, WasmError> {
        let (init_pages, max_pages) = match &module.memory {
            Some(m) => (m.min_pages, m.max_pages),
            None => (0, 0),
        };
        let init_bytes = (init_pages as usize)
            .checked_mul(WASM_PAGE_BYTES)
            .ok_or(WasmError::MemoryOob)?;
        let mut memory = vec![0u8; init_bytes];
        for seg in &module.data {
            let start = seg.offset as usize;
            let end = start
                .checked_add(seg.bytes.len())
                .ok_or(WasmError::MemoryOob)?;
            if end > memory.len() {
                return Err(WasmError::MemoryOob);
            }
            memory[start..end].copy_from_slice(&seg.bytes);
        }
        let globals = module.globals.iter().map(|g| g.init).collect();
        let cap = if fuel_limit == 0 {
            WASM_DEFAULT_FUEL
        } else {
            fuel_limit.min(WASM_DEFAULT_FUEL)
        };
        Ok(Self {
            module,
            memory,
            max_pages,
            globals,
            fuel_limit: cap,
            fuel_remaining: cap,
        })
    }

    pub fn sha256(&self) -> [u8; 32] {
        self.module.sha256
    }

    pub fn memory(&self) -> &[u8] {
        &self.memory
    }

    #[inline]
    fn burn_fuel(&mut self) -> Result<(), WasmError> {
        if self.fuel_remaining == 0 {
            return Err(WasmError::FuelExhausted);
        }
        self.fuel_remaining -= 1;
        Ok(())
    }

    #[inline]
    fn push(stack: &mut Vec<WasmVal>, val: WasmVal) -> Result<(), WasmError> {
        if stack.len() >= WASM_MAX_STACK_DEPTH {
            return Err(WasmError::StackOverflow);
        }
        stack.push(val);
        Ok(())
    }

    #[inline]
    fn pop(stack: &mut Vec<WasmVal>) -> Result<WasmVal, WasmError> {
        stack.pop().ok_or(WasmError::Trap)
    }

    #[inline]
    fn mem_addr(base: i32, offset: u32, width: usize, len: usize) -> Result<usize, WasmError> {
        let addr = (base as u32 as usize)
            .checked_add(offset as usize)
            .ok_or(WasmError::MemoryOob)?;
        let end = addr.checked_add(width).ok_or(WasmError::MemoryOob)?;
        if end > len {
            return Err(WasmError::MemoryOob);
        }
        Ok(addr)
    }

    fn build_call_frame(
        &self,
        local_func_idx: usize,
        args: &[WasmVal],
        base_stack_height: usize,
    ) -> Result<CallFrame, WasmError> {
        let body = self
            .module
            .funcs
            .get(local_func_idx)
            .ok_or(WasmError::Trap)?;
        let ftype = self
            .module
            .types
            .get(body.type_idx as usize)
            .ok_or(WasmError::Trap)?;
        if args.len() != ftype.params.len() {
            return Err(WasmError::InvalidArgs);
        }
        let mut locals = Vec::with_capacity(ftype.params.len() + body.locals.len());
        for (arg, &ty) in args.iter().zip(ftype.params.iter()) {
            if !arg.matches(ty) {
                return Err(WasmError::InvalidArgs);
            }
            locals.push(*arg);
        }
        for &ty in &body.locals {
            locals.push(ty.default_val());
        }
        let end_pc = body.code.len().saturating_sub(1);
        Ok(CallFrame {
            func_idx: local_func_idx,
            pc: 0,
            locals,
            ctrl: vec![CtrlFrame {
                kind: CtrlKind::Func,
                start_pc: 0,
                end_pc,
                stack_height: base_stack_height,
                arity: ftype.results.len(),
            }],
        })
    }

    fn branch(
        frame: &mut CallFrame,
        stack: &mut Vec<WasmVal>,
        label_idx: u32,
    ) -> Result<bool, WasmError> {
        let depth = label_idx as usize;
        if depth >= frame.ctrl.len() {
            return Err(WasmError::Trap);
        }
        let target_idx = frame.ctrl.len() - 1 - depth;
        let target = frame.ctrl[target_idx];
        match target.kind {
            CtrlKind::Loop => {
                if stack.len() < target.stack_height {
                    return Err(WasmError::Trap);
                }
                stack.truncate(target.stack_height);
                frame.ctrl.truncate(target_idx + 1);
                frame.pc = target.start_pc;
                Ok(false)
            }
            CtrlKind::Block | CtrlKind::If | CtrlKind::Func => {
                if stack.len() < target.arity {
                    return Err(WasmError::Trap);
                }
                let saved_start = stack.len() - target.arity;
                let saved: Vec<WasmVal> = stack.drain(saved_start..).collect();
                if stack.len() < target.stack_height {
                    return Err(WasmError::Trap);
                }
                stack.truncate(target.stack_height);
                stack.extend(saved);
                if matches!(target.kind, CtrlKind::Func) {
                    return Ok(true);
                }
                frame.ctrl.truncate(target_idx);
                frame.pc = target.end_pc + 1;
                Ok(false)
            }
        }
    }

    /// Runs an exported function with `i64` C-ABI arguments coerced to its parameter types.
    pub fn run_i64_args(
        &mut self,
        export_name: &str,
        raw_args: &[i64],
        host: &mut dyn WasmHost,
    ) -> Result<WasmRunOutcome, WasmError> {
        let func_global_idx = self
            .module
            .func_exports
            .iter()
            .find(|(name, _)| name == export_name)
            .map(|(_, idx)| *idx as usize)
            .ok_or(WasmError::ExportNotFound)?;

        let import_count = self.module.imports.len();
        let type_idx = if func_global_idx < import_count {
            self.module.imports[func_global_idx].type_idx as usize
        } else {
            self.module.funcs[func_global_idx - import_count].type_idx as usize
        };
        let ftype = self.module.types.get(type_idx).ok_or(WasmError::Trap)?;
        if raw_args.len() != ftype.params.len() {
            return Err(WasmError::InvalidArgs);
        }
        let mut typed_args = Vec::with_capacity(raw_args.len());
        for (&raw, &ty) in raw_args.iter().zip(ftype.params.iter()) {
            let v = match ty {
                ValType::I32 => WasmVal::I32(raw as i32),
                ValType::I64 => WasmVal::I64(raw),
                ValType::F32 => WasmVal::F32(canon_f32_bits(raw as u32)),
                ValType::F64 => WasmVal::F64(canon_f64_bits(raw as u64)),
            };
            typed_args.push(v);
        }
        self.run(export_name, &typed_args, host)
    }

    /// Runs an exported function with typed `WasmVal` arguments and a custom `WasmHost`.
    pub fn run(
        &mut self,
        export_name: &str,
        args: &[WasmVal],
        host: &mut dyn WasmHost,
    ) -> Result<WasmRunOutcome, WasmError> {
        self.fuel_remaining = self.fuel_limit;
        let func_global_idx = self
            .module
            .func_exports
            .iter()
            .find(|(name, _)| name == export_name)
            .map(|(_, idx)| *idx as usize)
            .ok_or(WasmError::ExportNotFound)?;

        let import_count = self.module.imports.len();
        if func_global_idx < import_count {
            let imp_kind = self.module.imports[func_global_idx].kind;
            let type_idx = self.module.imports[func_global_idx].type_idx as usize;
            let (param_types, result_types) = {
                let ftype = self.module.types.get(type_idx).ok_or(WasmError::Trap)?;
                (ftype.params.as_slice(), ftype.results.clone())
            };
            if args.len() != param_types.len() {
                return Err(WasmError::InvalidArgs);
            }
            for (arg, &ty) in args.iter().zip(param_types.iter()) {
                if !arg.matches(ty) {
                    return Err(WasmError::InvalidArgs);
                }
            }
            self.burn_fuel()?;
            let results = host.call(imp_kind, args, &result_types, &mut self.memory)?;
            if results.len() != result_types.len() {
                return Err(WasmError::Trap);
            }
            return Ok(WasmRunOutcome {
                results,
                fuel_used: self.fuel_limit - self.fuel_remaining,
                sha256: self.module.sha256,
            });
        }

        let entry_local_idx = func_global_idx - import_count;
        let entry_frame = self.build_call_frame(entry_local_idx, args, 0)?;
        let expected_results = self.module.types
            [self.module.funcs[entry_local_idx].type_idx as usize]
            .results
            .len();

        let mut stack: Vec<WasmVal> = Vec::with_capacity(64);
        let mut call_stack: Vec<CallFrame> = vec![entry_frame];

        while let Some(frame) = call_stack.last_mut() {
            let instr = *self.module.funcs[frame.func_idx]
                .code
                .get(frame.pc)
                .ok_or(WasmError::Trap)?;
            self.burn_fuel()?;
            frame.pc += 1;

            match instr {
                Instr::Unreachable => return Err(WasmError::Trap),
                Instr::Nop => {}
                Instr::Block(meta) => {
                    if frame.ctrl.len() >= WASM_MAX_STACK_DEPTH {
                        return Err(WasmError::StackOverflow);
                    }
                    frame.ctrl.push(CtrlFrame {
                        kind: CtrlKind::Block,
                        start_pc: frame.pc,
                        end_pc: meta.end_pc,
                        stack_height: stack.len(),
                        arity: meta.arity,
                    });
                }
                Instr::Loop(meta) => {
                    if frame.ctrl.len() >= WASM_MAX_STACK_DEPTH {
                        return Err(WasmError::StackOverflow);
                    }
                    frame.ctrl.push(CtrlFrame {
                        kind: CtrlKind::Loop,
                        start_pc: frame.pc,
                        end_pc: meta.end_pc,
                        stack_height: stack.len(),
                        arity: meta.arity,
                    });
                }
                Instr::If(meta) => {
                    let cond = Self::pop(&mut stack)?.as_i32()?;
                    if frame.ctrl.len() >= WASM_MAX_STACK_DEPTH {
                        return Err(WasmError::StackOverflow);
                    }
                    if cond != 0 {
                        frame.ctrl.push(CtrlFrame {
                            kind: CtrlKind::If,
                            start_pc: frame.pc,
                            end_pc: meta.end_pc,
                            stack_height: stack.len(),
                            arity: meta.arity,
                        });
                    } else if let Some(else_pc) = meta.else_pc {
                        frame.ctrl.push(CtrlFrame {
                            kind: CtrlKind::If,
                            start_pc: else_pc + 1,
                            end_pc: meta.end_pc,
                            stack_height: stack.len(),
                            arity: meta.arity,
                        });
                        frame.pc = else_pc + 1;
                    } else {
                        frame.pc = meta.end_pc + 1;
                    }
                }
                Instr::Else(end_pc) => {
                    // Finished executing the `then` branch; jump past `else` body to `End`.
                    frame.pc = end_pc;
                }
                Instr::End => {
                    let popped = frame.ctrl.pop().ok_or(WasmError::Trap)?;
                    if matches!(popped.kind, CtrlKind::Func) {
                        call_stack.pop();
                    }
                }
                Instr::Br(label) => {
                    if Self::branch(frame, &mut stack, label)? {
                        call_stack.pop();
                    }
                }
                Instr::BrIf(label) => {
                    let cond = Self::pop(&mut stack)?.as_i32()?;
                    if cond != 0 && Self::branch(frame, &mut stack, label)? {
                        call_stack.pop();
                    }
                }
                Instr::Return => {
                    let depth = (frame.ctrl.len() - 1) as u32;
                    if Self::branch(frame, &mut stack, depth)? {
                        call_stack.pop();
                    }
                }
                Instr::Call(idx) => {
                    let gi = idx as usize;
                    if gi < import_count {
                        let imp = &self.module.imports[gi];
                        let ftype = &self.module.types[imp.type_idx as usize];
                        let n = ftype.params.len();
                        if stack.len() < n {
                            return Err(WasmError::Trap);
                        }
                        let start = stack.len() - n;
                        let call_args: Vec<WasmVal> = stack.drain(start..).collect();
                        for (a, &ty) in call_args.iter().zip(ftype.params.iter()) {
                            if !a.matches(ty) {
                                return Err(WasmError::Trap);
                            }
                        }
                        let res =
                            host.call(imp.kind, &call_args, &ftype.results, &mut self.memory)?;
                        if res.len() != ftype.results.len() {
                            return Err(WasmError::Trap);
                        }
                        for (v, &ty) in res.into_iter().zip(ftype.results.iter()) {
                            let norm = match (v, ty) {
                                (WasmVal::F32(b), ValType::F32) => WasmVal::F32(canon_f32_bits(b)),
                                (WasmVal::F64(b), ValType::F64) => WasmVal::F64(canon_f64_bits(b)),
                                _ if v.matches(ty) => v,
                                _ => return Err(WasmError::Trap),
                            };
                            Self::push(&mut stack, norm)?;
                        }
                    } else {
                        let li = gi - import_count;
                        let body = self.module.funcs.get(li).ok_or(WasmError::Trap)?;
                        let ftype = &self.module.types[body.type_idx as usize];
                        let n = ftype.params.len();
                        if call_stack.len() >= WASM_MAX_STACK_DEPTH {
                            return Err(WasmError::StackOverflow);
                        }
                        if stack.len() < n {
                            return Err(WasmError::Trap);
                        }
                        let start = stack.len() - n;
                        let call_args: Vec<WasmVal> = stack.drain(start..).collect();
                        let new_frame = self.build_call_frame(li, &call_args, stack.len())?;
                        call_stack.push(new_frame);
                    }
                }
                Instr::Drop => {
                    Self::pop(&mut stack)?;
                }
                Instr::Select => {
                    let c = Self::pop(&mut stack)?.as_i32()?;
                    let v2 = Self::pop(&mut stack)?;
                    let v1 = Self::pop(&mut stack)?;
                    Self::push(&mut stack, if c != 0 { v1 } else { v2 })?;
                }
                Instr::LocalGet(idx) => {
                    let v = *frame.locals.get(idx as usize).ok_or(WasmError::Trap)?;
                    Self::push(&mut stack, v)?;
                }
                Instr::LocalSet(idx) => {
                    let v = Self::pop(&mut stack)?;
                    let slot = frame.locals.get_mut(idx as usize).ok_or(WasmError::Trap)?;
                    *slot = v;
                }
                Instr::LocalTee(idx) => {
                    let v = *stack.last().ok_or(WasmError::Trap)?;
                    let slot = frame.locals.get_mut(idx as usize).ok_or(WasmError::Trap)?;
                    *slot = v;
                }
                Instr::GlobalGet(idx) => {
                    let v = *self.globals.get(idx as usize).ok_or(WasmError::Trap)?;
                    Self::push(&mut stack, v)?;
                }
                Instr::GlobalSet(idx) => {
                    let i = idx as usize;
                    let def = self.module.globals.get(i).ok_or(WasmError::Trap)?;
                    if !def.mutable {
                        return Err(WasmError::Trap);
                    }
                    let v = Self::pop(&mut stack)?;
                    if !v.matches(def.val_type) {
                        return Err(WasmError::Trap);
                    }
                    self.globals[i] = v;
                }
                Instr::I32Load(off) => {
                    let base = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::mem_addr(base, off, 4, self.memory.len())?;
                    let b = &self.memory[a..a + 4];
                    Self::push(
                        &mut stack,
                        WasmVal::I32(i32::from_le_bytes([b[0], b[1], b[2], b[3]])),
                    )?;
                }
                Instr::I64Load(off) => {
                    let base = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::mem_addr(base, off, 8, self.memory.len())?;
                    let b = &self.memory[a..a + 8];
                    Self::push(
                        &mut stack,
                        WasmVal::I64(i64::from_le_bytes([
                            b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7],
                        ])),
                    )?;
                }
                Instr::F32Load(off) => {
                    let base = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::mem_addr(base, off, 4, self.memory.len())?;
                    let b = &self.memory[a..a + 4];
                    Self::push(
                        &mut stack,
                        WasmVal::F32(canon_f32_bits(u32::from_le_bytes([b[0], b[1], b[2], b[3]]))),
                    )?;
                }
                Instr::F64Load(off) => {
                    let base = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::mem_addr(base, off, 8, self.memory.len())?;
                    let b = &self.memory[a..a + 8];
                    Self::push(
                        &mut stack,
                        WasmVal::F64(canon_f64_bits(u64::from_le_bytes([
                            b[0], b[1], b[2], b[3], b[4], b[5], b[6], b[7],
                        ]))),
                    )?;
                }
                Instr::I32Store(off) => {
                    let val = Self::pop(&mut stack)?.as_i32()?;
                    let base = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::mem_addr(base, off, 4, self.memory.len())?;
                    self.memory[a..a + 4].copy_from_slice(&val.to_le_bytes());
                }
                Instr::I64Store(off) => {
                    let val = Self::pop(&mut stack)?.as_i64_strict()?;
                    let base = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::mem_addr(base, off, 8, self.memory.len())?;
                    self.memory[a..a + 8].copy_from_slice(&val.to_le_bytes());
                }
                Instr::F32Store(off) => {
                    let bits = match Self::pop(&mut stack)? {
                        WasmVal::F32(b) => canon_f32_bits(b),
                        _ => return Err(WasmError::Trap),
                    };
                    let base = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::mem_addr(base, off, 4, self.memory.len())?;
                    self.memory[a..a + 4].copy_from_slice(&bits.to_le_bytes());
                }
                Instr::F64Store(off) => {
                    let bits = match Self::pop(&mut stack)? {
                        WasmVal::F64(b) => canon_f64_bits(b),
                        _ => return Err(WasmError::Trap),
                    };
                    let base = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::mem_addr(base, off, 8, self.memory.len())?;
                    self.memory[a..a + 8].copy_from_slice(&bits.to_le_bytes());
                }
                Instr::MemorySize => {
                    if self.module.memory.is_none() {
                        return Err(WasmError::MemoryOob);
                    }
                    let pages = (self.memory.len() / WASM_PAGE_BYTES) as i32;
                    Self::push(&mut stack, WasmVal::I32(pages))?;
                }
                Instr::MemoryGrow => {
                    if self.module.memory.is_none() {
                        return Err(WasmError::MemoryOob);
                    }
                    let delta = Self::pop(&mut stack)?.as_i32()? as u32;
                    let cur_pages = (self.memory.len() / WASM_PAGE_BYTES) as u32;
                    let Some(new_pages) = cur_pages.checked_add(delta) else {
                        Self::push(&mut stack, WasmVal::I32(-1))?;
                        continue;
                    };
                    if new_pages > self.max_pages {
                        Self::push(&mut stack, WasmVal::I32(-1))?;
                        continue;
                    }
                    let new_len = (new_pages as usize) * WASM_PAGE_BYTES;
                    self.memory.resize(new_len, 0);
                    Self::push(&mut stack, WasmVal::I32(cur_pages as i32))?;
                }
                Instr::I32Const(v) => Self::push(&mut stack, WasmVal::I32(v))?,
                Instr::I64Const(v) => Self::push(&mut stack, WasmVal::I64(v))?,
                Instr::F32Const(b) => Self::push(&mut stack, WasmVal::F32(canon_f32_bits(b)))?,
                Instr::F64Const(b) => Self::push(&mut stack, WasmVal::F64(canon_f64_bits(b)))?,
                Instr::I32Eqz => {
                    let a = Self::pop(&mut stack)?.as_i32()?;
                    Self::push(&mut stack, WasmVal::I32((a == 0) as i32))?;
                }
                Instr::I32Eq => bin_i32(&mut stack, |a, b| (a == b) as i32)?,
                Instr::I32Ne => bin_i32(&mut stack, |a, b| (a != b) as i32)?,
                Instr::I32LtS => bin_i32(&mut stack, |a, b| (a < b) as i32)?,
                Instr::I32LtU => bin_i32(&mut stack, |a, b| ((a as u32) < (b as u32)) as i32)?,
                Instr::I32GtS => bin_i32(&mut stack, |a, b| (a > b) as i32)?,
                Instr::I32GtU => bin_i32(&mut stack, |a, b| ((a as u32) > (b as u32)) as i32)?,
                Instr::I32LeS => bin_i32(&mut stack, |a, b| (a <= b) as i32)?,
                Instr::I32LeU => bin_i32(&mut stack, |a, b| ((a as u32) <= (b as u32)) as i32)?,
                Instr::I32GeS => bin_i32(&mut stack, |a, b| (a >= b) as i32)?,
                Instr::I32GeU => bin_i32(&mut stack, |a, b| ((a as u32) >= (b as u32)) as i32)?,
                Instr::I64Eqz => {
                    let a = Self::pop(&mut stack)?.as_i64_strict()?;
                    Self::push(&mut stack, WasmVal::I32((a == 0) as i32))?;
                }
                Instr::I64Eq => cmp_i64(&mut stack, |a, b| a == b)?,
                Instr::I64Ne => cmp_i64(&mut stack, |a, b| a != b)?,
                Instr::I64LtS => cmp_i64(&mut stack, |a, b| a < b)?,
                Instr::I64LtU => cmp_i64(&mut stack, |a, b| (a as u64) < (b as u64))?,
                Instr::I64GtS => cmp_i64(&mut stack, |a, b| a > b)?,
                Instr::I64GtU => cmp_i64(&mut stack, |a, b| (a as u64) > (b as u64))?,
                Instr::I64LeS => cmp_i64(&mut stack, |a, b| a <= b)?,
                Instr::I64LeU => cmp_i64(&mut stack, |a, b| (a as u64) <= (b as u64))?,
                Instr::I64GeS => cmp_i64(&mut stack, |a, b| a >= b)?,
                Instr::I64GeU => cmp_i64(&mut stack, |a, b| (a as u64) >= (b as u64))?,
                Instr::F32Eq => cmp_f32(&mut stack, |a, b| a == b)?,
                Instr::F32Ne => cmp_f32(&mut stack, |a, b| a != b)?,
                Instr::F32Lt => cmp_f32(&mut stack, |a, b| a < b)?,
                Instr::F32Gt => cmp_f32(&mut stack, |a, b| a > b)?,
                Instr::F32Le => cmp_f32(&mut stack, |a, b| a <= b)?,
                Instr::F32Ge => cmp_f32(&mut stack, |a, b| a >= b)?,
                Instr::F64Eq => cmp_f64(&mut stack, |a, b| a == b)?,
                Instr::F64Ne => cmp_f64(&mut stack, |a, b| a != b)?,
                Instr::F64Lt => cmp_f64(&mut stack, |a, b| a < b)?,
                Instr::F64Gt => cmp_f64(&mut stack, |a, b| a > b)?,
                Instr::F64Le => cmp_f64(&mut stack, |a, b| a <= b)?,
                Instr::F64Ge => cmp_f64(&mut stack, |a, b| a >= b)?,
                Instr::I32Add => bin_i32(&mut stack, i32::wrapping_add)?,
                Instr::I32Sub => bin_i32(&mut stack, i32::wrapping_sub)?,
                Instr::I32Mul => bin_i32(&mut stack, i32::wrapping_mul)?,
                Instr::I32DivS => {
                    let b = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::pop(&mut stack)?.as_i32()?;
                    if b == 0 || (a == i32::MIN && b == -1) {
                        return Err(WasmError::Trap);
                    }
                    Self::push(&mut stack, WasmVal::I32(a.wrapping_div(b)))?;
                }
                Instr::I32DivU => {
                    let b = Self::pop(&mut stack)?.as_i32()? as u32;
                    let a = Self::pop(&mut stack)?.as_i32()? as u32;
                    if b == 0 {
                        return Err(WasmError::Trap);
                    }
                    Self::push(&mut stack, WasmVal::I32((a / b) as i32))?;
                }
                Instr::I32RemS => {
                    let b = Self::pop(&mut stack)?.as_i32()?;
                    let a = Self::pop(&mut stack)?.as_i32()?;
                    if b == 0 {
                        return Err(WasmError::Trap);
                    }
                    let res = if a == i32::MIN && b == -1 {
                        0
                    } else {
                        a.wrapping_rem(b)
                    };
                    Self::push(&mut stack, WasmVal::I32(res))?;
                }
                Instr::I32RemU => {
                    let b = Self::pop(&mut stack)?.as_i32()? as u32;
                    let a = Self::pop(&mut stack)?.as_i32()? as u32;
                    if b == 0 {
                        return Err(WasmError::Trap);
                    }
                    Self::push(&mut stack, WasmVal::I32((a % b) as i32))?;
                }
                Instr::I32And => bin_i32(&mut stack, |a, b| a & b)?,
                Instr::I32Or => bin_i32(&mut stack, |a, b| a | b)?,
                Instr::I32Xor => bin_i32(&mut stack, |a, b| a ^ b)?,
                Instr::I32Shl => bin_i32(&mut stack, |a, b| a.wrapping_shl(b as u32))?,
                Instr::I32ShrS => bin_i32(&mut stack, |a, b| a.wrapping_shr(b as u32))?,
                Instr::I32ShrU => bin_i32(&mut stack, |a, b| {
                    ((a as u32).wrapping_shr(b as u32)) as i32
                })?,
                Instr::I64Add => bin_i64(&mut stack, i64::wrapping_add)?,
                Instr::I64Sub => bin_i64(&mut stack, i64::wrapping_sub)?,
                Instr::I64Mul => bin_i64(&mut stack, i64::wrapping_mul)?,
                Instr::I64DivS => {
                    let b = Self::pop(&mut stack)?.as_i64_strict()?;
                    let a = Self::pop(&mut stack)?.as_i64_strict()?;
                    if b == 0 || (a == i64::MIN && b == -1) {
                        return Err(WasmError::Trap);
                    }
                    Self::push(&mut stack, WasmVal::I64(a.wrapping_div(b)))?;
                }
                Instr::I64DivU => {
                    let b = Self::pop(&mut stack)?.as_i64_strict()? as u64;
                    let a = Self::pop(&mut stack)?.as_i64_strict()? as u64;
                    if b == 0 {
                        return Err(WasmError::Trap);
                    }
                    Self::push(&mut stack, WasmVal::I64((a / b) as i64))?;
                }
                Instr::I64RemS => {
                    let b = Self::pop(&mut stack)?.as_i64_strict()?;
                    let a = Self::pop(&mut stack)?.as_i64_strict()?;
                    if b == 0 {
                        return Err(WasmError::Trap);
                    }
                    let res = if a == i64::MIN && b == -1 {
                        0
                    } else {
                        a.wrapping_rem(b)
                    };
                    Self::push(&mut stack, WasmVal::I64(res))?;
                }
                Instr::I64RemU => {
                    let b = Self::pop(&mut stack)?.as_i64_strict()? as u64;
                    let a = Self::pop(&mut stack)?.as_i64_strict()? as u64;
                    if b == 0 {
                        return Err(WasmError::Trap);
                    }
                    Self::push(&mut stack, WasmVal::I64((a % b) as i64))?;
                }
                Instr::I64And => bin_i64(&mut stack, |a, b| a & b)?,
                Instr::I64Or => bin_i64(&mut stack, |a, b| a | b)?,
                Instr::I64Xor => bin_i64(&mut stack, |a, b| a ^ b)?,
                Instr::I64Shl => bin_i64(&mut stack, |a, b| a.wrapping_shl(b as u32))?,
                Instr::I64ShrS => bin_i64(&mut stack, |a, b| a.wrapping_shr(b as u32))?,
                Instr::I64ShrU => bin_i64(&mut stack, |a, b| {
                    ((a as u64).wrapping_shr(b as u32)) as i64
                })?,
                Instr::F32Abs => {
                    let a = Self::pop(&mut stack)?.as_f32()?;
                    Self::push(&mut stack, WasmVal::F32(canon_f32_bits(a.abs().to_bits())))?;
                }
                Instr::F32Neg => {
                    let a = Self::pop(&mut stack)?.as_f32()?;
                    Self::push(&mut stack, WasmVal::F32(canon_f32_bits((-a).to_bits())))?;
                }
                Instr::F32Sqrt => {
                    let a = Self::pop(&mut stack)?.as_f32()?;
                    Self::push(&mut stack, WasmVal::F32(canon_f32_bits(a.sqrt().to_bits())))?;
                }
                Instr::F32Add => bin_f32(&mut stack, |a, b| a + b)?,
                Instr::F32Sub => bin_f32(&mut stack, |a, b| a - b)?,
                Instr::F32Mul => bin_f32(&mut stack, |a, b| a * b)?,
                Instr::F32Div => bin_f32(&mut stack, |a, b| a / b)?,
                Instr::F64Abs => {
                    let a = Self::pop(&mut stack)?.as_f64()?;
                    Self::push(&mut stack, WasmVal::F64(canon_f64_bits(a.abs().to_bits())))?;
                }
                Instr::F64Neg => {
                    let a = Self::pop(&mut stack)?.as_f64()?;
                    Self::push(&mut stack, WasmVal::F64(canon_f64_bits((-a).to_bits())))?;
                }
                Instr::F64Sqrt => {
                    let a = Self::pop(&mut stack)?.as_f64()?;
                    Self::push(&mut stack, WasmVal::F64(canon_f64_bits(a.sqrt().to_bits())))?;
                }
                Instr::F64Add => bin_f64(&mut stack, |a, b| a + b)?,
                Instr::F64Sub => bin_f64(&mut stack, |a, b| a - b)?,
                Instr::F64Mul => bin_f64(&mut stack, |a, b| a * b)?,
                Instr::F64Div => bin_f64(&mut stack, |a, b| a / b)?,
                Instr::I32WrapI64 => {
                    let a = Self::pop(&mut stack)?.as_i64_strict()?;
                    Self::push(&mut stack, WasmVal::I32(a as i32))?;
                }
                Instr::I64ExtendI32S => {
                    let a = Self::pop(&mut stack)?.as_i32()?;
                    Self::push(&mut stack, WasmVal::I64(a as i64))?;
                }
                Instr::I64ExtendI32U => {
                    let a = Self::pop(&mut stack)?.as_i32()?;
                    Self::push(&mut stack, WasmVal::I64(a as u32 as i64))?;
                }
            }
        }

        if stack.len() < expected_results {
            return Err(WasmError::Trap);
        }
        let start = stack.len() - expected_results;
        let results = stack.drain(start..).collect();
        Ok(WasmRunOutcome {
            results,
            fuel_used: self.fuel_limit - self.fuel_remaining,
            sha256: self.module.sha256,
        })
    }
}

#[inline]
fn bin_i32<F: FnOnce(i32, i32) -> i32>(stack: &mut Vec<WasmVal>, f: F) -> Result<(), WasmError> {
    let b = WasmCartridgeVm::pop(stack)?.as_i32()?;
    let a = WasmCartridgeVm::pop(stack)?.as_i32()?;
    WasmCartridgeVm::push(stack, WasmVal::I32(f(a, b)))
}

#[inline]
fn bin_i64<F: FnOnce(i64, i64) -> i64>(stack: &mut Vec<WasmVal>, f: F) -> Result<(), WasmError> {
    let b = WasmCartridgeVm::pop(stack)?.as_i64_strict()?;
    let a = WasmCartridgeVm::pop(stack)?.as_i64_strict()?;
    WasmCartridgeVm::push(stack, WasmVal::I64(f(a, b)))
}

#[inline]
fn cmp_i64<F: FnOnce(i64, i64) -> bool>(stack: &mut Vec<WasmVal>, f: F) -> Result<(), WasmError> {
    let b = WasmCartridgeVm::pop(stack)?.as_i64_strict()?;
    let a = WasmCartridgeVm::pop(stack)?.as_i64_strict()?;
    WasmCartridgeVm::push(stack, WasmVal::I32(f(a, b) as i32))
}

#[inline]
fn cmp_f32<F: FnOnce(f32, f32) -> bool>(stack: &mut Vec<WasmVal>, f: F) -> Result<(), WasmError> {
    let b = WasmCartridgeVm::pop(stack)?.as_f32()?;
    let a = WasmCartridgeVm::pop(stack)?.as_f32()?;
    WasmCartridgeVm::push(stack, WasmVal::I32(f(a, b) as i32))
}

#[inline]
fn cmp_f64<F: FnOnce(f64, f64) -> bool>(stack: &mut Vec<WasmVal>, f: F) -> Result<(), WasmError> {
    let b = WasmCartridgeVm::pop(stack)?.as_f64()?;
    let a = WasmCartridgeVm::pop(stack)?.as_f64()?;
    WasmCartridgeVm::push(stack, WasmVal::I32(f(a, b) as i32))
}

#[inline]
fn bin_f32<F: FnOnce(f32, f32) -> f32>(stack: &mut Vec<WasmVal>, f: F) -> Result<(), WasmError> {
    let b = WasmCartridgeVm::pop(stack)?.as_f32()?;
    let a = WasmCartridgeVm::pop(stack)?.as_f32()?;
    WasmCartridgeVm::push(stack, WasmVal::F32(canon_f32_bits(f(a, b).to_bits())))
}

#[inline]
fn bin_f64<F: FnOnce(f64, f64) -> f64>(stack: &mut Vec<WasmVal>, f: F) -> Result<(), WasmError> {
    let b = WasmCartridgeVm::pop(stack)?.as_f64()?;
    let a = WasmCartridgeVm::pop(stack)?.as_f64()?;
    WasmCartridgeVm::push(stack, WasmVal::F64(canon_f64_bits(f(a, b).to_bits())))
}

/// C-ABI pre-validator for a WASM cartridge binary.
///
/// Returns `0` on valid module, negative `WASM_ERR_*` code on failure.
///
/// # Safety
/// Caller must ensure `wasm_ptr` is readable for `wasm_len` bytes, and `out_sha256` (when
/// non-null) is writable for 32 bytes and disjoint from `wasm_ptr`.
#[no_mangle]
pub unsafe extern "C" fn psy_wasm_validate(
    wasm_ptr: *const u8,
    wasm_len: usize,
    out_sha256: *mut u8,
) -> i32 {
    if wasm_len == 0 {
        return WASM_ERR_INVALID_ARGS;
    }
    if !out_sha256.is_null() && !ranges_disjoint(wasm_ptr, wasm_len, out_sha256, 32) {
        return WASM_ERR_INVALID_ARGS;
    }
    let Some(wasm) = slice_from_raw(wasm_ptr, wasm_len) else {
        return WASM_ERR_INVALID_ARGS;
    };
    if wasm.len() > WASM_MAX_BINARY_BYTES {
        return WASM_ERR_VALIDATION;
    }
    if !out_sha256.is_null() {
        let Some(sha_out) = slice_from_raw_mut(out_sha256, 32) else {
            return WASM_ERR_INVALID_ARGS;
        };
        let digest = sha256_bytes_safe(wasm);
        sha_out.copy_from_slice(&digest);
    }
    match WasmModule::parse(wasm) {
        Ok(_) => WASM_OK,
        Err(e) => e.code(),
    }
}

/// C-ABI fuel-metered WebAssembly MVP execution entrypoint.
///
/// Return codes:
/// - `0`: ok
/// - `-1`: invalid args / pointers
/// - `-2`: validation / magic / size error
/// - `-3`: rejected import (non-`"psy"` / WASI)
/// - `-4`: fuel exhausted
/// - `-5`: memory out-of-bounds / >256 pages
/// - `-6`: stack overflow / >256 depth
/// - `-7`: runtime trap / unreachable / div-by-zero
/// - `-8`: export not found
///
/// # Safety
/// Caller must ensure all non-null pointers are valid, aligned, sized as specified,
/// and output pointers do not overlap input buffers or each other.
#[no_mangle]
#[allow(clippy::too_many_arguments)]
pub unsafe extern "C" fn psy_wasm_run_i64(
    wasm_ptr: *const u8,
    wasm_len: usize,
    export_ptr: *const u8,
    export_len: usize,
    args_ptr: *const i64,
    arg_count: usize,
    fuel_limit: u64,
    out_result: *mut i64,
    out_fuel_used: *mut u64,
    out_sha256: *mut u8,
    out_host_calls: *mut u32,
) -> i32 {
    if wasm_len == 0 || export_len == 0 {
        return WASM_ERR_INVALID_ARGS;
    }
    // Validate disjointness between every output range and all inputs/other outputs.
    let res_n = usize::from(!out_result.is_null());
    let fuel_n = usize::from(!out_fuel_used.is_null());
    let sha_n = if out_sha256.is_null() { 0 } else { 32 };
    let host_n = usize::from(!out_host_calls.is_null());

    if !ranges_disjoint(wasm_ptr, wasm_len, out_result, res_n)
        || !ranges_disjoint(export_ptr, export_len, out_result, res_n)
        || !ranges_disjoint(args_ptr, arg_count, out_result, res_n)
        || !ranges_disjoint(wasm_ptr, wasm_len, out_fuel_used, fuel_n)
        || !ranges_disjoint(export_ptr, export_len, out_fuel_used, fuel_n)
        || !ranges_disjoint(args_ptr, arg_count, out_fuel_used, fuel_n)
        || !ranges_disjoint(wasm_ptr, wasm_len, out_sha256, sha_n)
        || !ranges_disjoint(export_ptr, export_len, out_sha256, sha_n)
        || !ranges_disjoint(args_ptr, arg_count, out_sha256, sha_n)
        || !ranges_disjoint(wasm_ptr, wasm_len, out_host_calls, host_n)
        || !ranges_disjoint(export_ptr, export_len, out_host_calls, host_n)
        || !ranges_disjoint(args_ptr, arg_count, out_host_calls, host_n)
        || !ranges_disjoint(out_result, res_n, out_fuel_used, fuel_n)
        || !ranges_disjoint(out_result, res_n, out_sha256, sha_n)
        || !ranges_disjoint(out_result, res_n, out_host_calls, host_n)
        || !ranges_disjoint(out_fuel_used, fuel_n, out_sha256, sha_n)
        || !ranges_disjoint(out_fuel_used, fuel_n, out_host_calls, host_n)
        || !ranges_disjoint(out_sha256, sha_n, out_host_calls, host_n)
    {
        return WASM_ERR_INVALID_ARGS;
    }

    let Some(wasm) = slice_from_raw(wasm_ptr, wasm_len) else {
        return WASM_ERR_INVALID_ARGS;
    };
    let Some(export_bytes) = slice_from_raw(export_ptr, export_len) else {
        return WASM_ERR_INVALID_ARGS;
    };
    let Some(args) = slice_from_raw(args_ptr, arg_count) else {
        return WASM_ERR_INVALID_ARGS;
    };
    let Ok(export_name) = std::str::from_utf8(export_bytes) else {
        return WASM_ERR_INVALID_ARGS;
    };
    if out_result.is_null() {
        return WASM_ERR_INVALID_ARGS;
    }
    let Some(res_out) = slice_from_raw_mut(out_result, 1) else {
        return WASM_ERR_INVALID_ARGS;
    };
    let fuel_out = if out_fuel_used.is_null() {
        None
    } else {
        match slice_from_raw_mut(out_fuel_used, 1) {
            Some(s) => Some(s),
            None => return WASM_ERR_INVALID_ARGS,
        }
    };
    let sha_out = if out_sha256.is_null() {
        None
    } else {
        match slice_from_raw_mut(out_sha256, 32) {
            Some(s) => Some(s),
            None => return WASM_ERR_INVALID_ARGS,
        }
    };
    let host_out = if out_host_calls.is_null() {
        None
    } else {
        match slice_from_raw_mut(out_host_calls, 1) {
            Some(s) => Some(s),
            None => return WASM_ERR_INVALID_ARGS,
        }
    };

    if wasm.len() > WASM_MAX_BINARY_BYTES {
        return WASM_ERR_VALIDATION;
    }
    if let Some(s) = sha_out {
        let digest = sha256_bytes_safe(wasm);
        s.copy_from_slice(&digest);
    }

    let mut vm = match WasmCartridgeVm::from_bytes(wasm, fuel_limit) {
        Ok(vm) => vm,
        Err(e) => return e.code(),
    };
    let mut host = NullPsyHost::default();
    let outcome = match vm.run_i64_args(export_name, args, &mut host) {
        Ok(o) => o,
        Err(e) => {
            if let Some(h) = host_out {
                h[0] = host.host_calls;
            }
            return e.code();
        }
    };

    res_out[0] = outcome.results.first().map_or(0, |v| v.as_i64());
    if let Some(f) = fuel_out {
        f[0] = outcome.fuel_used;
    }
    if let Some(h) = host_out {
        h[0] = host.host_calls;
    }
    WASM_OK
}

#[cfg(test)]
mod tests {
    use super::*;

    fn push_leb_u32(out: &mut Vec<u8>, mut v: u32) {
        loop {
            let mut b = (v & 0x7F) as u8;
            v >>= 7;
            if v != 0 {
                b |= 0x80;
            }
            out.push(b);
            if v == 0 {
                break;
            }
        }
    }

    fn push_leb_i32(out: &mut Vec<u8>, mut v: i32) {
        loop {
            let b = (v & 0x7F) as u8;
            v >>= 7;
            let done = (v == 0 && (b & 0x40) == 0) || (v == -1 && (b & 0x40) != 0);
            out.push(if done { b } else { b | 0x80 });
            if done {
                break;
            }
        }
    }

    fn push_sec(out: &mut Vec<u8>, id: u8, body: &[u8]) {
        out.push(id);
        push_leb_u32(out, body.len() as u32);
        out.extend_from_slice(body);
    }

    fn push_name(out: &mut Vec<u8>, s: &str) {
        push_leb_u32(out, s.len() as u32);
        out.extend_from_slice(s.as_bytes());
    }

    fn wasm_header() -> Vec<u8> {
        b"\0asm\x01\x00\x00\x00".to_vec()
    }

    fn build_single_func_module(
        params: &[u8],
        results: &[u8],
        locals: &[(u32, u8)],
        code: &[u8],
        mem_pages: Option<(u32, Option<u32>)>,
        globals: &[(u8, u8, &[u8])],
    ) -> Vec<u8> {
        let mut m = wasm_header();

        // Type section (1)
        let mut t = Vec::new();
        t.push(1);
        t.push(0x60);
        push_leb_u32(&mut t, params.len() as u32);
        t.extend_from_slice(params);
        push_leb_u32(&mut t, results.len() as u32);
        t.extend_from_slice(results);
        push_sec(&mut m, 1, &t);

        // Function section (3)
        push_sec(&mut m, 3, &[1, 0]);

        // Memory section (5)
        if let Some((min, max_opt)) = mem_pages {
            let mut mem = vec![1];
            if let Some(max) = max_opt {
                mem.push(0x01);
                push_leb_u32(&mut mem, min);
                push_leb_u32(&mut mem, max);
            } else {
                mem.push(0x00);
                push_leb_u32(&mut mem, min);
            }
            push_sec(&mut m, 5, &mem);
        }

        // Global section (6)
        if !globals.is_empty() {
            let mut g = Vec::new();
            push_leb_u32(&mut g, globals.len() as u32);
            for &(ty, mutab, init) in globals {
                g.push(ty);
                g.push(mutab);
                g.extend_from_slice(init);
                g.push(0x0B);
            }
            push_sec(&mut m, 6, &g);
        }

        // Export section (7)
        let mut e = vec![1];
        push_name(&mut e, "run");
        e.push(0x00);
        e.push(0);
        push_sec(&mut m, 7, &e);

        // Code section (10)
        let mut body = Vec::new();
        push_leb_u32(&mut body, locals.len() as u32);
        for &(cnt, ty) in locals {
            push_leb_u32(&mut body, cnt);
            body.push(ty);
        }
        body.extend_from_slice(code);
        body.push(0x0B);

        let mut c = vec![1];
        push_leb_u32(&mut c, body.len() as u32);
        c.extend_from_slice(&body);
        push_sec(&mut m, 10, &c);
        m
    }

    fn run_cabi(
        wasm: &[u8],
        export: &str,
        args: &[i64],
        fuel: u64,
    ) -> (i32, i64, u64, [u8; 32], u32) {
        let mut res = 0i64;
        let mut fuel_used = 0u64;
        let mut sha = [0u8; 32];
        let mut calls = 0u32;
        let rc = unsafe {
            psy_wasm_run_i64(
                wasm.as_ptr(),
                wasm.len(),
                export.as_ptr(),
                export.len(),
                if args.is_empty() {
                    std::ptr::null()
                } else {
                    args.as_ptr()
                },
                args.len(),
                fuel,
                &mut res,
                &mut fuel_used,
                sha.as_mut_ptr(),
                &mut calls,
            )
        };
        (rc, res, fuel_used, sha, calls)
    }

    #[test]
    fn test_add_and_sha256_attestation() {
        // (func (export "run") (param i32 i32) (result i32) local.get 0 local.get 1 i32.add)
        let wasm = build_single_func_module(
            &[0x7F, 0x7F],
            &[0x7F],
            &[],
            &[0x20, 0, 0x20, 1, 0x6A],
            None,
            &[],
        );
        let expected_sha = sha256_bytes_safe(&wasm);
        let (rc, res, fuel_used, sha, calls) = run_cabi(&wasm, "run", &[19, 23], 1000);
        assert_eq!(rc, WASM_OK);
        assert_eq!(res, 42);
        assert_eq!(fuel_used, 4);
        assert_eq!(sha, expected_sha);
        assert_eq!(calls, 0);

        // Missing export -> -8
        let (rc_miss, _, _, _, _) = run_cabi(&wasm, "nope", &[1, 2], 1000);
        assert_eq!(rc_miss, WASM_ERR_EXPORT_NOT_FOUND);
    }

    #[test]
    fn test_loop_factorial_branch_locals_and_globals() {
        // Iterative factorial using global 0 (acc) initialized to 1, param 0 = n.
        // block { loop { local.get 0; i32.eqz; br_if 1; global.get 0; local.get 0; i32.mul; global.set 0; local.get 0; i32.const 1; i32.sub; local.set 0; br 0 } } global.get 0
        let code = [
            0x02, 0x40, // block
            0x03, 0x40, // loop
            0x20, 0x00, 0x45, 0x0D, 0x01, // if n == 0 break block
            0x23, 0x00, 0x20, 0x00, 0x6C, 0x24, 0x00, // acc = acc * n
            0x20, 0x00, 0x41, 0x01, 0x6B, 0x21, 0x00, // n = n - 1
            0x0C, 0x00, // continue loop
            0x0B, 0x0B, // end loop, end block
            0x23, 0x00, // return acc
        ];
        let wasm = build_single_func_module(
            &[0x7F],
            &[0x7F],
            &[],
            &code,
            None,
            &[(0x7F, 1, &[0x41, 0x01])],
        );
        let (rc, res, fuel_used, _, _) = run_cabi(&wasm, "run", &[6], 10_000);
        assert_eq!(rc, WASM_OK);
        assert_eq!(res, 720);
        assert!(fuel_used > 20);
    }

    #[test]
    fn test_memory_load_store_oob_and_page_cap() {
        // Store arg0 at addr 0, load it back, plus test OOB read at arg1.
        let code = [
            0x41, 0x00, // i32.const 0
            0x20, 0x00, // local.get 0
            0x36, 0x02, 0x00, // i32.store align=2 off=0
            0x20, 0x01, // local.get 1 (read addr)
            0x28, 0x02, 0x00, // i32.load align=2 off=0
        ];
        let wasm =
            build_single_func_module(&[0x7F, 0x7F], &[0x7F], &[], &code, Some((1, Some(2))), &[]);
        let (rc, res, _, _, _) = run_cabi(&wasm, "run", &[0x12345678, 0], 1000);
        assert_eq!(rc, WASM_OK);
        assert_eq!(res, 0x12345678);

        // OOB load -> -5
        let (rc_oob, _, _, _, _) = run_cabi(&wasm, "run", &[1, 65536], 1000);
        assert_eq!(rc_oob, WASM_ERR_MEMORY_OOB);

        // Memory declaration > 256 pages -> -5
        let big_mem =
            build_single_func_module(&[], &[0x7F], &[], &[0x41, 0], Some((257, None)), &[]);
        let (rc_big, _, _, _, _) = run_cabi(&big_mem, "run", &[], 1000);
        assert_eq!(rc_big, WASM_ERR_MEMORY_OOB);
    }

    #[test]
    fn test_canonical_nan_normalization_f32_and_f64() {
        // f32.const signaling non-canonical NaN (0x7fa0_1234) -> must become 0x7fc0_0000
        let mut f32_code = vec![0x43];
        f32_code.extend_from_slice(&0x7fa0_1234u32.to_le_bytes());
        let w32 = build_single_func_module(&[], &[0x7D], &[], &f32_code, None, &[]);
        let (rc32, res32, _, _, _) = run_cabi(&w32, "run", &[], 100);
        assert_eq!(rc32, WASM_OK);
        assert_eq!(res32 as u32, WASM_CANON_NAN_F32);

        // f64.const non-canonical NaN (0x7ff0_0000_0000_0042) -> must become 0x7ff8_0000_0000_0000
        let mut f64_code = vec![0x44];
        f64_code.extend_from_slice(&0x7ff0_0000_0000_0042u64.to_le_bytes());
        let w64 = build_single_func_module(&[], &[0x7C], &[], &f64_code, None, &[]);
        let (rc64, res64, _, _, _) = run_cabi(&w64, "run", &[], 100);
        assert_eq!(rc64, WASM_OK);
        assert_eq!(res64 as u64, WASM_CANON_NAN_F64);

        // 0.0 / 0.0 -> canonical f64 NaN
        let mut div_code = vec![0x44];
        div_code.extend_from_slice(&0.0f64.to_le_bytes());
        div_code.push(0x44);
        div_code.extend_from_slice(&0.0f64.to_le_bytes());
        div_code.push(0xA3); // f64.div
        let wdiv = build_single_func_module(&[], &[0x7C], &[], &div_code, None, &[]);
        let (rcd, resd, _, _, _) = run_cabi(&wdiv, "run", &[], 100);
        assert_eq!(rcd, WASM_OK);
        assert_eq!(resd as u64, WASM_CANON_NAN_F64);
    }

    #[test]
    fn test_reject_wasi_import_and_allow_psy_import() {
        let build_with_import = |mod_name: &str, field_name: &str| {
            let mut m = wasm_header();
            // Type 0: () -> i32
            push_sec(&mut m, 1, &[1, 0x60, 0, 1, 0x7F]);
            // Import section (2)
            let mut imp = vec![1];
            push_name(&mut imp, mod_name);
            push_name(&mut imp, field_name);
            imp.push(0x00); // func
            imp.push(0x00); // type 0
            push_sec(&mut m, 2, &imp);
            // Function section (3): 1 local wrapper func of type 0
            push_sec(&mut m, 3, &[1, 0]);
            // Export section (7): export local func 1 as "run"
            let mut exp = vec![1];
            push_name(&mut exp, "run");
            exp.push(0x00);
            exp.push(1);
            push_sec(&mut m, 7, &exp);
            // Code section (10): call 0 (the import) and return its result
            push_sec(&mut m, 10, &[1, 4, 0, 0x10, 0x00, 0x0B]);
            m
        };

        let wasi = build_with_import("wasi_snapshot_preview1", "fd_write");
        let (rc_wasi, _, _, _, _) = run_cabi(&wasi, "run", &[], 1000);
        assert_eq!(rc_wasi, WASM_ERR_REJECTED_IMPORT);

        let psy_bad = build_with_import("psy", "open_socket");
        let (rc_bad, _, _, _, _) = run_cabi(&psy_bad, "run", &[], 1000);
        assert_eq!(rc_bad, WASM_ERR_REJECTED_IMPORT);

        let psy_ok = build_with_import("psy", "frame_info");
        let (rc_ok, res_ok, _, _, calls) = run_cabi(&psy_ok, "run", &[], 1000);
        assert_eq!(rc_ok, WASM_OK);
        assert_eq!(res_ok, 0);
        assert_eq!(calls, 1);
    }

    #[test]
    fn test_fuel_exhaustion_and_stack_overflow_and_max_size() {
        // Infinite loop: (loop (br 0))
        let inf =
            build_single_func_module(&[], &[], &[], &[0x03, 0x40, 0x0C, 0x00, 0x0B], None, &[]);
        let (rc_fuel, _, _, _, _) = run_cabi(&inf, "run", &[], 500);
        assert_eq!(rc_fuel, WASM_ERR_FUEL_EXHAUSTED);

        // Unbounded recursion: (call 0)
        let rec = build_single_func_module(&[], &[], &[], &[0x10, 0x00], None, &[]);
        let (rc_stk, _, _, _, _) = run_cabi(&rec, "run", &[], WASM_DEFAULT_FUEL);
        assert_eq!(rc_stk, WASM_ERR_STACK_OVERFLOW);

        // Binary > 1 MiB -> -2
        let mut oversized = wasm_header();
        oversized.resize(WASM_MAX_BINARY_BYTES + 1, 0);
        let (rc_sz, _, _, _, _) = run_cabi(&oversized, "run", &[], 1000);
        assert_eq!(rc_sz, WASM_ERR_VALIDATION);

        // Division by zero -> -7
        let div0 =
            build_single_func_module(&[], &[0x7F], &[], &[0x41, 1, 0x41, 0, 0x6D], None, &[]);
        let (rc_div, _, _, _, _) = run_cabi(&div0, "run", &[], 1000);
        assert_eq!(rc_div, WASM_ERR_TRAP);
    }

    #[test]
    fn test_validate_and_invalid_pointers() {
        let wasm = build_single_func_module(&[], &[0x7F], &[], &[0x41, 7], None, &[]);
        let mut sha = [0u8; 32];
        unsafe {
            assert_eq!(
                psy_wasm_validate(wasm.as_ptr(), wasm.len(), sha.as_mut_ptr()),
                WASM_OK
            );
            assert_eq!(sha, sha256_bytes_safe(&wasm));
            assert_eq!(
                psy_wasm_validate(std::ptr::null(), 8, std::ptr::null_mut()),
                WASM_ERR_INVALID_ARGS
            );
            assert_eq!(
                psy_wasm_validate(wasm.as_ptr(), wasm.len(), wasm.as_ptr() as *mut u8),
                WASM_ERR_INVALID_ARGS
            );
            assert_eq!(
                psy_wasm_run_i64(
                    std::ptr::null(),
                    8,
                    b"run".as_ptr(),
                    3,
                    std::ptr::null(),
                    0,
                    100,
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                    std::ptr::null_mut(),
                    std::ptr::null_mut()
                ),
                WASM_ERR_INVALID_ARGS
            );
        }
        // Negative literal test (-1) via LEB128
        let mut neg = vec![0x41];
        push_leb_i32(&mut neg, -1);
        let wneg = build_single_func_module(&[], &[0x7F], &[], &neg, None, &[]);
        let (rc, res, _, _, _) = run_cabi(&wneg, "run", &[], 100);
        assert_eq!(rc, WASM_OK);
        assert_eq!(res, -1);
    }
}

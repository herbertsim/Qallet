/-
Copyright (c) 2026 QuantuLabs. All rights reserved.
Released under Apache 2.0 license as described in the file LICENSE.
Authors: Lean Colada Engine Contributors
-/
import Basalt.Codec

/-! # Decoded vault layout

Characterizes successful vault decoding by byte layout and shows that base allocations decode
with no active plan.
-/

open Aeneas Aeneas.Std Result
namespace Basalt
/-- Byte layout of Rust `decode`; account ownership and PDA checks are external. -/
def RecordLayout (state : Slice U8) (r : basalt_core.Record) : Prop :=
  r.domain.val = state.val.extract 8 40 ∧
  r.key.val = state.val.extract 40 72 ∧
  (∃ bs : Array U8 8#usize, bs.val = state.val.extract 72 80 ∧
    r.nonce = core.num.U64.from_le_bytes bs) ∧
  state.val[80]? = some r.bump ∧
  r.extended = decide (state.length = 121) ∧
  (if state.length = 121 then
    r.head.val = state.val.extract 81 113 ∧
    ∃ bs : Array U8 8#usize, bs.val = state.val.extract 113 121 ∧
      r.expiry = core.num.U64.from_le_bytes bs
   else r.head = Array.repeat 32#usize 0#u8 ∧ r.expiry = 0#u64)
/-- Decoding accepts exactly 81- or 121-byte records with the vault magic and returns their
specified field layout. -/
theorem decode_spec (state : Slice U8) :
    basalt_core.decode state ⦃ result =>
      match result with
      | none => ¬ ((state.length = 81 ∨ state.length = 121) ∧
          state.val.take 8 = basalt_core.MAGIC.val)
      | some r => (state.length = 81 ∨ state.length = 121) ∧
          state.val.take 8 = basalt_core.MAGIC.val ∧ RecordLayout state r ⦄ := by
  unfold basalt_core.decode
  simp only [core.array.Array.index, core.ops.index.IndexSlice,
    core.slice.index.SliceIndexRangeFullSlice, core.slice.index.Slice.index,
    core.slice.index.SliceIndexRangeFullSlice.index]
  simp only [basalt_core.PLAN_VAULT_LEN, basalt_core.VAULT_LEN]
  split <;> (try split)
  all_goals repeat' step
  all_goals simp_all [Slice.len, Slice.length, RecordLayout, Slice.eq_iff, Array.to_slice, List.slice]
  all_goals split
  all_goals repeat' step
  all_goals simp_all
  · have hs : state.length = 121 := by
      have hh : Slice.len state = 121#usize := by assumption
      have hv := congrArg UScalar.val hh
      simpa [Slice.len, Slice.length] using hv
    simp_all [Slice.length]
    constructor
    · exact ⟨_, ‹_›, rfl⟩
    · exact ⟨_, ‹_›, rfl⟩
  · exact ⟨_, ‹_›, rfl⟩
/-- A vault record decodes successfully exactly when its length is 81 or 121 bytes and its first
eight bytes match the vault magic. -/
theorem decode_accepts_iff (state : Slice U8) :
    (∃ r, basalt_core.decode state = ok (some r)) ↔
      (state.length = 81 ∨ state.length = 121) ∧
        state.val.take 8 = basalt_core.MAGIC.val := by
  have h := decode_spec state
  obtain ⟨result, eq, post⟩ : ∃ result, basalt_core.decode state = ok result ∧
      (match result with
       | none => ¬ ((state.length = 81 ∨ state.length = 121) ∧
           state.val.take 8 = basalt_core.MAGIC.val)
       | some r => (state.length = 81 ∨ state.length = 121) ∧
           state.val.take 8 = basalt_core.MAGIC.val ∧ RecordLayout state r) := by
    cases he : basalt_core.decode state <;> simp_all
  cases result with
  | none => simp_all
  | some r => simp_all
/-- Decoding an accepted 81-byte record yields base allocation with zero head and expiry. -/
theorem decode_base_plan_zero (state : Slice U8) (r : basalt_core.Record)
    (size : state.length = 81) (accepted : basalt_core.decode state = ok (some r)) :
    r.extended = false ∧ r.head = Array.repeat 32#usize 0#u8 ∧ r.expiry = 0#u64 := by
  have h := decode_spec state
  rw [accepted] at h
  simp only [WP.spec_ok] at h
  have layout := h.2.2
  simp_all [RecordLayout]
end Basalt

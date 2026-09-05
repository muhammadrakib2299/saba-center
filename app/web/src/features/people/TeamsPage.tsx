/**
 * Teams — named groups of people. Grouping and nothing more: a permission belongs to a
 * person, never to a team, so putting someone in a team changes what they are *called*, not
 * what they may do. The page says so, because the word suggests otherwise.
 *
 * A card grid rather than a table: there are a handful of these, each with a list of faces.
 */

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { Team } from "../../api/client";
import * as Icon from "../../components/icons";
import { ICON } from "../../components/icons";
import { useToast } from "../../components/toast";
import {
  Button,
  Callout,
  ConfirmDialog,
  Drawer,
  EmptyState,
  Field,
  IconButton,
  Modal,
  Page,
  PageFill,
  PageHeader,
  Panel,
  Pill,
  RelativeTime,
  SkeletonTiles,
  inputClass,
  problemOf,
  selectClass,
  textareaClass,
  useTicker,
} from "../../components/ui";
import { Avatar } from "../account/Avatar";
import { ROLE_LABEL, ROLE_TONE, useCan } from "../account/session";

export function TeamsPage() {
  useTicker(60_000);
  const { can } = useCan();
  const queryClient = useQueryClient();
  const toast = useToast();
  const teams = useQuery({ queryKey: ["teams"], queryFn: api.teams });
  const [editing, setEditing] = useState<Team | null | "new">(null);
  const [members, setMembers] = useState<Team | null>(null);
  const [deleting, setDeleting] = useState<Team | null>(null);

  const remove = useMutation({
    mutationFn: (team: Team) => api.deleteTeam(team.id),
    onSuccess: () => {
      setDeleting(null);
      toast.success("Team removed", "Its members keep their accounts and everything else.");
      queryClient.invalidateQueries({ queryKey: ["teams"] });
      queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (error) => toast.error("Could not remove it", problemOf(error)?.detail),
  });

  const rows = teams.data ?? [];
  const manage = can("users.manage");

  return (
    <Page>
      <PageHeader
        title="Teams"
        actions={
          manage ? (
            <Button variant="primary" onClick={() => setEditing("new")}>
              <Icon.Plus size={12} {...ICON} />
              New team
            </Button>
          ) : undefined
        }
      />
      <PageFill>
        <Callout tone="neutral" compact className="mb-3">
          A team is a name for a group of people. It carries no permission of its own — what a
          person may do is set on their account, on the Users page.
        </Callout>
        {teams.isLoading ? (
          <SkeletonTiles count={3} />
        ) : teams.error ? (
          <Panel error={teams.error} onRetry={() => teams.refetch()}>
            <span />
          </Panel>
        ) : rows.length === 0 ? (
          <Panel rise={1}>
            <EmptyState
              title="No teams yet"
              hint="Make one when a group of people needs a name — a shift, a desk, a client."
              icon={<Icon.Team size={16} {...ICON} />}
              action={
                manage ? (
                  <Button variant="primary" onClick={() => setEditing("new")}>
                    <Icon.Plus size={12} {...ICON} />
                    New team
                  </Button>
                ) : undefined
              }
            />
          </Panel>
        ) : (
          <div className="grid gap-3 md:grid-cols-2 2xl:grid-cols-3">
            {rows.map((team, index) => (
              <Panel
                key={team.id}
                title={team.name}
                icon={<Icon.Team size={13} {...ICON} />}
                hint={`${team.member_count} ${team.member_count === 1 ? "person" : "people"}`}
                rise={((index % 4) + 1) as 1 | 2 | 3 | 4}
                actions={
                  manage ? (
                    <>
                      <IconButton label="Edit team" onClick={() => setEditing(team)}>
                        <Icon.EditPerson size={14} {...ICON} />
                      </IconButton>
                      <IconButton label="Remove team" tone="danger" onClick={() => setDeleting(team)}>
                        <Icon.Trash size={14} {...ICON} />
                      </IconButton>
                    </>
                  ) : undefined
                }
                footer={
                  <span>
                    made <RelativeTime value={team.created_at} />
                  </span>
                }
              >
                {team.description && (
                  <p className="mb-2.5 text-[12px] leading-relaxed text-muted">{team.description}</p>
                )}
                {team.members.length === 0 ? (
                  <p className="text-[12px] text-faint">Nobody in it yet.</p>
                ) : (
                  <ul className="divide-y divide-line">
                    {team.members.map((member) => (
                      <li key={member.id} className="flex items-center gap-2.5 py-1.5 text-[12px]">
                        <Avatar user={member} src={api.userAvatarUrl(member.id, member.avatar_at)} size={22} />
                        <span className="min-w-0 flex-1 truncate text-ink">
                          {member.full_name || member.username}
                          {member.full_name && <span className="ml-1 text-faint">@{member.username}</span>}
                        </span>
                        <Pill value={ROLE_LABEL[member.role]} kind="plain" tone={ROLE_TONE[member.role]} size="sm" />
                        {!member.active && <Pill value="off" kind="plain" tone="bad" size="sm" />}
                      </li>
                    ))}
                  </ul>
                )}
                {manage && (
                  <Button size="sm" variant="ghost" className="mt-2" onClick={() => setMembers(team)}>
                    <Icon.People size={11} {...ICON} />
                    Manage members
                  </Button>
                )}
              </Panel>
            ))}
          </div>
        )}
      </PageFill>

      {editing && <TeamDialog team={editing === "new" ? null : editing} onClose={() => setEditing(null)} />}
      {members && <MembersDrawer team={members} onClose={() => setMembers(null)} />}
      {deleting && (
        <ConfirmDialog
          title={`Remove ${deleting.name}?`}
          tone="danger"
          body="The people in it keep their accounts and permissions. Only the grouping goes."
          confirmLabel="Remove team"
          loading={remove.isPending}
          onConfirm={() => remove.mutate(deleting)}
          onCancel={() => setDeleting(null)}
        />
      )}
    </Page>
  );
}

function TeamDialog({ team, onClose }: { team: Team | null; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState(team?.name ?? "");
  const [description, setDescription] = useState(team?.description ?? "");
  const save = useMutation({
    mutationFn: () => (team ? api.updateTeam(team.id, { name, description }) : api.createTeam({ name, description })),
    onSuccess: () => {
      toast.success(team ? "Team updated" : "Team created");
      queryClient.invalidateQueries({ queryKey: ["teams"] });
      onClose();
    },
    onError: (error) => toast.error("That did not save", problemOf(error)?.detail),
  });
  return (
    <Modal
      width="sm"
      title={team ? "Edit team" : "New team"}
      icon={<Icon.Team size={16} {...ICON} />}
      onClose={onClose}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={save.isPending} disabled={!name.trim()} onClick={() => save.mutate()}>
            {team ? "Save" : "Create"}
          </Button>
        </>
      }
    >
      <form
        className="space-y-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (name.trim()) save.mutate();
        }}
      >
        <Field label="Name">
          <input autoFocus className={inputClass} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
        </Field>
        <Field label="What it is for" hint="Optional.">
          <textarea className={textareaClass} value={description} maxLength={500} onChange={(e) => setDescription(e.target.value)} />
        </Field>
      </form>
    </Modal>
  );
}

function MembersDrawer({ team, onClose }: { team: Team; onClose: () => void }) {
  const queryClient = useQueryClient();
  const toast = useToast();
  const live = useQuery({ queryKey: ["teams", team.id], queryFn: () => api.team(team.id) });
  const people = useQuery({ queryKey: ["users", "all"], queryFn: () => api.users({ page_size: 200 }) });
  const [picked, setPicked] = useState<string>("");

  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ["teams"] });
    queryClient.invalidateQueries({ queryKey: ["users"] });
  };
  const add = useMutation({
    mutationFn: (userId: number) => api.addTeamMember(team.id, userId),
    onSuccess: () => {
      setPicked("");
      refresh();
    },
    onError: (error) => toast.error("Could not add them", problemOf(error)?.detail),
  });
  const remove = useMutation({
    mutationFn: (userId: number) => api.removeTeamMember(team.id, userId),
    onSuccess: () => refresh(),
    onError: (error) => toast.error("Could not remove them", problemOf(error)?.detail),
  });

  const current = live.data ?? team;
  const inTeam = new Set(current.members.map((member) => member.id));
  const candidates = (people.data?.items ?? []).filter((user) => !inTeam.has(user.id) && user.active);

  return (
    <Drawer title={current.name} subtitle="Members" icon={<Icon.Team size={16} {...ICON} />} onClose={onClose}>
      <div className="space-y-4">
        <form
          className="flex items-end gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            if (picked) add.mutate(Number(picked));
          }}
        >
          <Field label="Add a person">
            <select className={selectClass} value={picked} onChange={(e) => setPicked(e.target.value)}>
              <option value="">Choose someone…</option>
              {candidates.map((user) => (
                <option key={user.id} value={user.id}>
                  {user.full_name ? `${user.full_name} (@${user.username})` : user.username}
                </option>
              ))}
            </select>
          </Field>
          <Button variant="primary" type="submit" disabled={!picked} loading={add.isPending}>
            Add
          </Button>
        </form>
        {current.members.length === 0 ? (
          <p className="text-[12px] text-muted">Nobody in this team yet.</p>
        ) : (
          <ul className="divide-y divide-line rounded-[7px] border border-line">
            {current.members.map((member) => (
              <li key={member.id} className="flex items-center gap-2.5 px-3 py-2 text-[12.5px]">
                <Avatar user={member} src={api.userAvatarUrl(member.id, member.avatar_at)} size={24} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-ink">{member.full_name || member.username}</span>
                  <span className="block truncate text-[11px] text-faint">@{member.username}</span>
                </span>
                <Pill value={ROLE_LABEL[member.role]} kind="plain" tone={ROLE_TONE[member.role]} size="sm" />
                <IconButton label="Remove from team" tone="danger" size="sm" onClick={() => remove.mutate(member.id)}>
                  <Icon.X size={12} {...ICON} />
                </IconButton>
              </li>
            ))}
          </ul>
        )}
      </div>
    </Drawer>
  );
}
